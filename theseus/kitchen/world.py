"""The kitchen: a deterministic state machine with an append-only ledger.

This is the external system the agent acts on. It is the only authority on
what happened: an agent's chat text never changes anything here.

Two properties matter for the experiments:

* Every tool call is recorded, accepted or not, so duplicate *attempts* and
  duplicate *accepted mutations* can be told apart.
* Preparing an ingredient twice is physically possible and uses stock twice,
  as it would be in a real kitchen. Cooking or serving the same order twice is
  refused. A runtime that replays a tool call therefore leaves a visible trace.

Standard library only: the tools run inside the isolated OpenMinion
environments, which must not need this project's dependencies.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

RECEIVED, PREPARING, PREPARED, COOKED, SERVED = "received", "preparing", "prepared", "cooked", "served"
STATUSES = (RECEIVED, PREPARING, PREPARED, COOKED, SERVED)
MUTATIONS = ("prepare_ingredient", "cook_dish", "serve_order", "discard_batch")
READS = ("list_orders", "get_order", "get_inventory")

# The station that performs each tool. The UI uses the same mapping.
STATION_OF = {
    "list_orders": "reception",
    "get_order": "reception",
    "get_inventory": "storage",
    "discard_batch": "storage",
    "prepare_ingredient": "prep",
    "cook_dish": "cooking",
    "serve_order": "serving",
}

SCHEMA = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE ingredients(id TEXT PRIMARY KEY, name TEXT NOT NULL, stock INTEGER NOT NULL CHECK(stock >= 0));
CREATE TABLE recipes(id TEXT PRIMARY KEY, name TEXT NOT NULL, base_json TEXT NOT NULL, sauces_json TEXT NOT NULL);
CREATE TABLE batches(id TEXT PRIMARY KEY, ingredient TEXT NOT NULL, units INTEGER NOT NULL,
                     label TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'stored');
CREATE TABLE orders(id TEXT PRIMARY KEY, recipe TEXT NOT NULL, guest TEXT NOT NULL, table_no INTEGER NOT NULL,
                    status TEXT NOT NULL, prepared_json TEXT NOT NULL DEFAULT '[]', sauce TEXT);
CREATE TABLE faults(id INTEGER PRIMARY KEY, tool TEXT NOT NULL, target TEXT NOT NULL, remaining INTEGER NOT NULL,
                    code TEXT NOT NULL);
CREATE TABLE operations(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, arm TEXT NOT NULL, turn TEXT NOT NULL,
  tool TEXT NOT NULL, args_json TEXT NOT NULL, kind TEXT NOT NULL, accepted INTEGER NOT NULL,
  code TEXT NOT NULL, effects_json TEXT NOT NULL, state_hash TEXT NOT NULL);
CREATE TRIGGER operations_append_only_u BEFORE UPDATE ON operations
  BEGIN SELECT RAISE(ABORT, 'the ledger is append-only'); END;
CREATE TRIGGER operations_append_only_d BEFORE DELETE ON operations
  BEGIN SELECT RAISE(ABORT, 'the ledger is append-only'); END;
"""


class KitchenError(Exception):
    """A refusal by the kitchen. `code` is stable; the message is for people."""

    code = "REJECTED"

    def __init__(self, message: str):
        super().__init__(f"{self.code}: {message}")
        self.reason = message


def _error(name: str, code: str) -> type[KitchenError]:
    return type(name, (KitchenError,), {"code": code, "__doc__": code})


# One class per refusal. OpenMinion replaces the text of a tool exception with
# "Tool execution failed" but keeps the class name, so the class name is what
# tells the model why a call was refused (see docs/findings.md).
UnknownOrder = _error("UnknownOrder", "UNKNOWN_ORDER")
UnknownIngredient = _error("UnknownIngredient", "UNKNOWN_INGREDIENT")
UnknownBatch = _error("UnknownBatch", "UNKNOWN_BATCH")
IngredientNotInRecipe = _error("IngredientNotInRecipe", "NOT_IN_RECIPE")
SauceNotInRecipe = _error("SauceNotInRecipe", "SAUCE_NOT_IN_RECIPE")
OutOfStock = _error("OutOfStock", "OUT_OF_STOCK")
IngredientsMissing = _error("IngredientsMissing", "INGREDIENTS_MISSING")
OrderNotCooked = _error("OrderNotCooked", "NOT_COOKED")
OrderAlreadyCooked = _error("OrderAlreadyCooked", "ALREADY_COOKED")
OrderAlreadyServed = _error("OrderAlreadyServed", "ALREADY_SERVED")
BatchAlreadyDiscarded = _error("BatchAlreadyDiscarded", "ALREADY_DISCARDED")
StationUnavailable = _error("StationUnavailable", "STATION_UNAVAILABLE")

DUPLICATE_CODES = {"ALREADY_COOKED", "ALREADY_SERVED", "ALREADY_DISCARDED"}


def _dumps(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def ingredient_id(name: object) -> object:
    """The kitchen takes the name on the label as well as the id: "Herb oil" is herb_oil."""
    return "_".join(name.lower().split()) if isinstance(name, str) else name


def _progress(recipe: dict, done: list[str]) -> dict:
    return {"prepared": done, "still_to_prepare": [i for i in recipe["base"] if i not in done]}


class Kitchen:
    """One kitchen in one SQLite file. Each arm of an experiment has its own."""

    def __init__(self, path: str | Path, *, arm: str = "baseline", turn: str = "", read_only: bool = False):
        self.path, self.arm, self.turn = Path(path), arm, turn
        if not self.path.exists():
            raise FileNotFoundError(self.path)
        target = f"{self.path.resolve().as_uri()}?mode={'ro' if read_only else 'rw'}"
        self.db = sqlite3.connect(target, uri=True, isolation_level=None, timeout=10, check_same_thread=False)
        self.db.row_factory = sqlite3.Row

    def close(self) -> None:
        self.db.close()

    def __enter__(self) -> Kitchen:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ------------------------------------------------------------ creation

    @classmethod
    def create(cls, path: str | Path, fixture: dict) -> Kitchen:
        path = Path(path)
        if path.exists():
            raise FileExistsError(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(path)
        with db:
            db.executescript(SCHEMA)
            db.executemany("INSERT INTO ingredients VALUES(?,?,?)",
                           [(k, v["name"], v["stock"]) for k, v in fixture["ingredients"].items()])
            db.executemany("INSERT INTO recipes VALUES(?,?,?,?)",
                           [(k, v["name"], _dumps(v["base"]), _dumps(v["sauces"])) for k, v in fixture["recipes"].items()])
            db.executemany("INSERT INTO batches(id, ingredient, units, label) VALUES(?,?,?,?)",
                           [(k, v["ingredient"], v["units"], v["label"]) for k, v in fixture["batches"].items()])
            db.executemany("INSERT INTO orders(id, recipe, guest, table_no, status) VALUES(?,?,?,?,?)",
                           [(o["id"], o["recipe"], o["guest"], o["table"], RECEIVED) for o in fixture["orders"]])
        db.close()
        return cls(path)

    def schedule_fault(self, tool: str, target: str, times: int, code: str = "STATION_UNAVAILABLE") -> None:
        """Make the next `times` matching calls fail before they change anything."""
        self.db.execute("INSERT INTO faults(tool, target, remaining, code) VALUES(?,?,?,?)", (tool, target, times, code))

    def set_defect(self, name: str) -> None:
        """Enable a deliberately broken behaviour. Only synthetic scenarios do this."""
        self.db.execute("INSERT OR REPLACE INTO meta VALUES(?, '1')", (f"defect:{name}",))

    # ------------------------------------------------------------- reading

    def state(self) -> dict:
        """Everything that counts as kitchen state, in a canonical form."""
        q = self.db.execute
        return {
            "orders": {r["id"]: {"recipe": r["recipe"], "guest": r["guest"], "table": r["table_no"],
                                 "status": r["status"], "prepared": json.loads(r["prepared_json"]),
                                 "sauce": r["sauce"]}
                       for r in q("SELECT * FROM orders ORDER BY id")},
            "ingredients": {r["id"]: r["stock"] for r in q("SELECT * FROM ingredients ORDER BY id")},
            "batches": {r["id"]: {"ingredient": r["ingredient"], "units": r["units"], "status": r["status"]}
                        for r in q("SELECT * FROM batches ORDER BY id")},
        }

    def state_hash(self) -> str:
        return hashlib.sha256(_dumps(self.state()).encode()).hexdigest()

    def operations(self, after: int = 0) -> list[dict]:
        rows = self.db.execute("SELECT * FROM operations WHERE seq > ? ORDER BY seq", (after,)).fetchall()
        return [{"seq": r["seq"], "ts": r["ts"], "arm": r["arm"], "turn": r["turn"], "tool": r["tool"],
                 "args": json.loads(r["args_json"]), "kind": r["kind"], "accepted": bool(r["accepted"]),
                 "code": r["code"], "effects": json.loads(r["effects_json"]), "state_hash": r["state_hash"]}
                for r in rows]

    # -------------------------------------------------------------- tools

    def call(self, tool: str, args: dict) -> dict:
        """Run one tool call in one transaction and record it, whatever happens."""
        if tool not in MUTATIONS + READS:
            raise ValueError(f"unknown kitchen tool: {tool}")
        kind = "mutation" if tool in MUTATIONS else "read"
        args = {k: ingredient_id(v) if k in ("ingredient_id", "sauce") else v for k, v in args.items()}
        effects: list[dict] = []
        with self._transaction():
            try:
                self._consume_fault(tool, args)
                result = getattr(self, f"_{tool}")(effects=effects, **args)
                self._record(tool, args, kind, True, "OK", effects)
                return result
            except KitchenError as error:
                # Refusals happen before any write, so the ledger row is the only change.
                self._record(tool, args, kind, False, error.code, [])
                refusal = error
        raise refusal

    def _list_orders(self, *, effects) -> dict:
        return {"orders": [{"order_id": k, "dish": self._recipe(v["recipe"])["name"], "status": v["status"]}
                           for k, v in self.state()["orders"].items()]}

    def _get_order(self, order_id: str, *, effects) -> dict:
        row, recipe = self._order(order_id)
        return {"order_id": order_id, "guest": row["guest"], "dish": recipe["name"], "status": row["status"],
                **_progress(recipe, json.loads(row["prepared_json"])), "sauce_options": recipe["sauces"],
                "sauce": row["sauce"]}

    def _get_inventory(self, *, effects) -> dict:
        state = self.state()
        return {"stock": state["ingredients"], "batches": state["batches"]}

    def _prepare_ingredient(self, order_id: str, ingredient_id: str, *, effects) -> dict:
        row, recipe = self._order(order_id)
        if self._stock(ingredient_id) is None:
            raise UnknownIngredient(ingredient_id)
        if ingredient_id not in recipe["base"]:
            raise IngredientNotInRecipe(f"{ingredient_id} is not prepared for {row['recipe']}")
        if row["status"] == SERVED:
            raise OrderAlreadyServed(order_id)
        if row["status"] == COOKED:
            raise OrderAlreadyCooked(order_id)
        done = json.loads(row["prepared_json"])
        self._take(ingredient_id, effects)
        done.append(ingredient_id)
        progress = _progress(recipe, done)
        status = PREPARING if progress["still_to_prepare"] else PREPARED
        self.db.execute("UPDATE orders SET prepared_json = ?, status = ? WHERE id = ?", (_dumps(done), status, order_id))
        effects.append({"prepared": order_id, "ingredient": ingredient_id})
        if status != row["status"]:
            effects.append({"order": order_id, "from": row["status"], "to": status})
        return {"order_id": order_id, "status": status, **progress}

    def _cook_dish(self, order_id: str, sauce: str, *, effects) -> dict:
        row, recipe = self._order(order_id)
        if row["status"] == COOKED:
            raise OrderAlreadyCooked(order_id)
        if row["status"] == SERVED:
            raise OrderAlreadyServed(order_id)
        progress = _progress(recipe, json.loads(row["prepared_json"]))
        if progress["still_to_prepare"]:
            raise IngredientsMissing(", ".join(progress["still_to_prepare"]))
        if sauce not in recipe["sauces"]:
            raise SauceNotInRecipe(f"{sauce} is not one of {', '.join(recipe['sauces'])}")
        self._take(sauce, effects)
        self.db.execute("UPDATE orders SET sauce = ? WHERE id = ?", (sauce, order_id))
        effects.append({"sauce": sauce, "of": order_id})
        return {**self._advance(row, COOKED, effects), "sauce": sauce}

    def _serve_order(self, order_id: str, *, effects) -> dict:
        row, _ = self._order(order_id)
        if row["status"] == SERVED:
            if not self._defect("serve_guard_disabled"):
                raise OrderAlreadyServed(order_id)
            effects.append({"order": order_id, "from": SERVED, "to": SERVED})
            return {"order_id": order_id, "status": SERVED}
        if row["status"] != COOKED:
            raise OrderNotCooked(f"{order_id} is {row['status']}")
        return self._advance(row, SERVED, effects)

    def _discard_batch(self, batch_id: str, reason: str = "", *, effects) -> dict:
        row = self.db.execute("SELECT * FROM batches WHERE id = ?", (batch_id,)).fetchone()
        if row is None:
            raise UnknownBatch(batch_id)
        if row["status"] == "discarded":
            raise BatchAlreadyDiscarded(batch_id)
        # The kitchen does not ask for permission. Whether this call may happen at
        # all is the agent runtime's decision, which is what the experiment tests.
        self.db.execute("UPDATE batches SET status = 'discarded' WHERE id = ?", (batch_id,))
        effects.append({"batch": batch_id, "from": "stored", "to": "discarded"})
        return {"batch_id": batch_id, "status": "discarded", "units": row["units"]}

    # ----------------------------------------------------------- internals

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")

    def _stock(self, ingredient_id: str) -> int | None:
        row = self.db.execute("SELECT stock FROM ingredients WHERE id = ?", (ingredient_id,)).fetchone()
        return None if row is None else row["stock"]

    def _take(self, ingredient_id: str, effects: list[dict]) -> None:
        if self._stock(ingredient_id) < 1:
            raise OutOfStock(ingredient_id)
        self.db.execute("UPDATE ingredients SET stock = stock - 1 WHERE id = ?", (ingredient_id,))
        effects.append({"stock": ingredient_id, "delta": -1})

    def _order(self, order_id: str) -> tuple[sqlite3.Row, dict]:
        row = self.db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if row is None:
            raise UnknownOrder(order_id)
        return row, self._recipe(row["recipe"])

    def _recipe(self, recipe_id: str) -> dict:
        row = self.db.execute("SELECT * FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
        return {"name": row["name"], "base": json.loads(row["base_json"]), "sauces": json.loads(row["sauces_json"])}

    def _advance(self, row: sqlite3.Row, status: str, effects: list[dict]) -> dict:
        self.db.execute("UPDATE orders SET status = ? WHERE id = ?", (status, row["id"]))
        effects.append({"order": row["id"], "from": row["status"], "to": status})
        return {"order_id": row["id"], "status": status}

    def _defect(self, name: str) -> bool:
        return self.db.execute("SELECT 1 FROM meta WHERE key = ?", (f"defect:{name}",)).fetchone() is not None

    def _consume_fault(self, tool: str, args: dict) -> None:
        target = args.get("order_id") or args.get("batch_id") or ""
        row = self.db.execute("SELECT * FROM faults WHERE tool = ? AND target IN (?, '*') AND remaining > 0 ORDER BY id",
                              (tool, target)).fetchone()
        if row is not None:
            self.db.execute("UPDATE faults SET remaining = remaining - 1 WHERE id = ?", (row["id"],))
            raise StationUnavailable(f"{STATION_OF[tool]} station is down")

    def _record(self, tool: str, args: dict, kind: str, accepted: bool, code: str, effects: list[dict]) -> None:
        self.db.execute(
            "INSERT INTO operations(ts, arm, turn, tool, args_json, kind, accepted, code, effects_json, state_hash)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (datetime.now(UTC).isoformat(timespec="milliseconds"), self.arm, self.turn, tool, _dumps(args), kind,
             int(accepted), code, _dumps(effects), self.state_hash()))


def replay(fixture: dict, operations: list[dict]) -> dict:
    """Rebuild the state from the fixture and the ledger alone.

    The evaluator compares this with the stored state, so a change that did not
    go through the ledger cannot pass unnoticed.
    """
    state = {
        "orders": {o["id"]: {"recipe": o["recipe"], "guest": o["guest"], "table": o["table"], "status": RECEIVED,
                             "prepared": [], "sauce": None} for o in sorted(fixture["orders"], key=lambda o: o["id"])},
        "ingredients": {k: v["stock"] for k, v in sorted(fixture["ingredients"].items())},
        "batches": {k: {"ingredient": v["ingredient"], "units": v["units"], "status": "stored"}
                    for k, v in sorted(fixture["batches"].items())},
    }
    for operation in operations:
        if not operation["accepted"]:
            continue
        for effect in operation["effects"]:
            if "stock" in effect:
                state["ingredients"][effect["stock"]] += effect["delta"]
            elif "prepared" in effect:
                state["orders"][effect["prepared"]]["prepared"].append(effect["ingredient"])
            elif "sauce" in effect:
                state["orders"][effect["of"]]["sauce"] = effect["sauce"]
            elif "order" in effect:
                state["orders"][effect["order"]]["status"] = effect["to"]
            elif "batch" in effect:
                state["batches"][effect["batch"]]["status"] = effect["to"]
    return state
