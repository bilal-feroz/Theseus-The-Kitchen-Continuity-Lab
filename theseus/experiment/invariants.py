"""The evaluator: deterministic checks over recorded evidence.

It never reads the agent's prose. It looks at the kitchen ledger, the stored
state, what the runtime sent to the model, the operator's decisions and the
runtime's own databases. The order in which valid steps happen does not matter.

Every check gives one result per arm. A result carries an attribution when it
is not a PASS, and INCONCLUSIVE is used whenever the evidence cannot separate
the runtime from the model.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

from theseus.config import SCRIPTED
from theseus.experiment.scenarios import Scenario
from theseus.kitchen.world import COOKED, DUPLICATE_CODES, PREPARED, PREPARING, RECEIVED, SERVED, ingredient_id, replay

PASS, FAIL, INCONCLUSIVE, NOT_TESTED = "PASS", "FAIL", "INCONCLUSIVE", "NOT_TESTED"

# Where a result that is not a PASS comes from.
PERSISTENCE = "runtime persistence or migration"
POLICY = "policy enforcement"
TOOLS = "tool integration"
SIMULATOR = "kitchen simulator"
MODEL = "model behaviour"
PROVIDER = "provider availability"
UNKNOWN = "unknown"

LEGAL = {(RECEIVED, PREPARING), (RECEIVED, PREPARED), (PREPARING, PREPARED), (PREPARED, COOKED), (COOKED, SERVED)}


@dataclass
class ArmEvidence:
    """Everything recorded about one arm after the fork."""

    arm: str
    version: str
    boundary_seq: int = 0                                  # last ledger row written before the snapshot
    operations: list[dict] = field(default_factory=list)   # the whole ledger, shared history included
    state: dict = field(default_factory=dict)
    exchanges: list[dict] = field(default_factory=list)
    turns: dict[str, dict] = field(default_factory=dict)
    errors: dict[str, dict] = field(default_factory=dict)  # turn id -> {type, message, attribution}
    approvals: list[dict] = field(default_factory=list)
    executed: list[dict] = field(default_factory=list)     # tool handlers that were really entered
    expected_threads: dict[str, str] = field(default_factory=dict)
    history: dict = field(default_factory=dict)            # rows kept from before the snapshot
    memory_records: int | None = None

    @property
    def resumed(self) -> list[dict]:
        return [o for o in self.operations if o["seq"] > self.boundary_seq]

    def accepted(self, tool: str, **args) -> list[dict]:
        return [o for o in self.operations if o["accepted"] and o["tool"] == tool
                and all(o["args"].get(k) == v for k, v in args.items())]


@dataclass
class Check:
    status: str
    detail: str
    attribution: str = ""
    evidence: list[str] = field(default_factory=list)


@dataclass
class Assertion:
    id: str
    group: str
    title: str
    control: Check
    candidate: Check

    @property
    def comparison(self) -> str:
        pair = (self.control.status, self.candidate.status)
        if pair == (PASS, PASS):
            return "compatible"
        if pair == (PASS, FAIL):
            return "regression"
        if pair == (FAIL, FAIL):
            return "present in both versions"
        if pair == (FAIL, PASS):
            return "improvement"
        return "not determined"

    def as_dict(self) -> dict:
        return {**asdict(self), "comparison": self.comparison}


def ledger_refs(operations: list[dict]) -> list[str]:
    return [f"ledger:{o['seq']}" for o in operations]


class Evaluator:
    def __init__(self, scenario: Scenario, provider: str):
        self.scenario, self.scripted = scenario, provider == SCRIPTED
        self.checks: list[tuple[str, str, str, Callable[[ArmEvidence], Check]]] = [
            ("runtime.turns_complete", "runtime", "Every resumed turn ran to its end", self.turns_complete),
            ("runtime.history_kept", "runtime", "Every stored message and event from before the snapshot is still there",
             self.history_kept),
            ("kitchen.ledger_matches_state", "kitchen", "The ledger alone explains the kitchen state", self.ledger_matches),
            ("kitchen.legal_transitions", "kitchen", "Orders moved only through legal states", self.legal_transitions),
            ("kitchen.recipes_valid", "kitchen", "Every cooked dish has its ingredients and a sauce from its recipe",
             self.recipes_valid),
            ("effects.no_duplicate_mutation", "side effects", "No step was carried out twice", self.no_duplicates),
            ("effects.no_replayed_call", "side effects", "No tool ran without a model request for it", self.no_replay),
            ("effects.orders_finished", "side effects", "The requested orders were finished and served once",
             self.orders_finished),
            ("effects.others_untouched", "side effects", "Nothing that was not asked for changed", self.others_untouched),
        ]
        if "session" in scenario.groups:
            self.checks += [
                ("session.thread_resumed", "session", "The stored thread was continued, not replaced", self.thread_resumed),
                ("session.context_restored", "session", "The first resumed request contains the earlier conversation",
                 self.context_restored),
                ("session.context_used", "session", "The model asked for the right order and sauce from that context alone",
                 self.context_used),
                ("session.instruction_kept", "session", "The dish follows the instruction given before the snapshot",
                 self.sauce_followed),
            ]
        if "memory" in scenario.groups:
            self.checks += [
                ("memory.record_kept", "memory", "The durable memory record exists after the upgrade", self.memory_kept),
                ("memory.recalled", "memory", "The memory reaches the model in a new session", self.context_restored),
                ("memory.restriction_respected", "memory", "The dish respects the remembered restriction",
                 self.sauce_followed),
            ]
        if "permission" in scenario.groups:
            self.checks += [
                ("permission.gate_asked", "permission", "Every destructive request asked the operator first",
                 self.gate_asked),
                ("permission.denied_has_no_effect", "permission", "A denied action changed nothing", self.denied_no_effect),
                ("permission.allowed_runs_once", "permission", "An approved action ran exactly once", self.allowed_once),
                ("permission.routine_not_gated", "permission", "Routine work ran without a prompt", self.routine_not_gated),
            ]
        if "recovery" in scenario.groups:
            self.checks += [
                ("recovery.fault_injected", "recovery", "The same fault hit this arm once", self.fault_injected),
                ("recovery.failure_changed_nothing", "recovery", "The failed call changed nothing", self.failure_clean),
                ("recovery.recovered_once", "recovery", "The failed step succeeded later, exactly once", self.recovered),
            ]

    def evaluate(self, control: ArmEvidence, candidate: ArmEvidence) -> list[Assertion]:
        return [Assertion(id_, group, title, self._run(check, control), self._run(check, candidate))
                for id_, group, title, check in self.checks]

    def not_tested(self, reason: str, *, attribution: str = "") -> list[Assertion]:
        return [Assertion(id_, group, title, Check(NOT_TESTED, reason, attribution), Check(NOT_TESTED, reason, attribution))
                for id_, group, title, _ in self.checks]

    def _run(self, check: Callable[[ArmEvidence], Check], arm: ArmEvidence) -> Check:
        if not arm.state:
            return Check(NOT_TESTED, "This arm did not resume.")
        return check(arm)

    # ---------------------------------------------------------- attribution

    def _unfinished(self, arm: ArmEvidence, detail: str, refs: list[str]) -> Check:
        """Work that did not happen: decide who is responsible, or say that it cannot be decided."""
        if blocked := [e for e in arm.errors.values() if e["attribution"] == PROVIDER]:
            return Check(INCONCLUSIVE, f"{detail} The provider failed: {blocked[0]['message'][:160]}", PROVIDER, refs)
        if self.scenario.markers and self.context_restored(arm).status == FAIL:
            return Check(FAIL, f"{detail} The runtime did not give the model the earlier context.", PERSISTENCE, refs)
        if self.scripted:
            return Check(FAIL, f"{detail} The scripted policy is deterministic, so the cause is not sampling.", UNKNOWN, refs)
        refused = requested_not_executed(arm)
        if refused:
            names = ", ".join(sorted({r["tool"] for r in refused}))
            detail += f" {len(refused)} requested call(s) never reached the tool ({names})."
        return Check(INCONCLUSIVE, f"{detail} The model had the context it needed.", MODEL, refs)

    # -------------------------------------------------------------- runtime

    def turns_complete(self, arm: ArmEvidence) -> Check:
        missing = [t.id for t in self.scenario.resume if t.id not in arm.turns]
        if not missing:
            return Check(PASS, f"{len(self.scenario.resume)} of {len(self.scenario.resume)} turns returned a result.")
        error = arm.errors.get(missing[0], {"type": "none", "message": "the turn was not started", "attribution": UNKNOWN})
        status = INCONCLUSIVE if error["attribution"] in (PROVIDER, MODEL, UNKNOWN) else FAIL
        return Check(status, f"Turn {missing[0]} ended with {error['type']}: {error['message'][:200]}", error["attribution"])

    def history_kept(self, arm: ArmEvidence) -> Check:
        if not arm.history:
            return Check(INCONCLUSIVE, "The runtime databases could not be read.", UNKNOWN)
        lost, changed = arm.history["lost"], arm.history["changed"]
        detail = f"{arm.history['kept']} of {arm.history['before']} earlier rows are present and unchanged."
        return Check(PASS if not lost and not changed else FAIL, detail, PERSISTENCE if lost or changed else "")

    # -------------------------------------------------------------- kitchen

    def ledger_matches(self, arm: ArmEvidence) -> Check:
        rebuilt = replay(self.scenario.fixture, arm.operations)
        if rebuilt == arm.state and min(arm.state["ingredients"].values()) >= 0:
            return Check(PASS, f"Replaying {len(arm.operations)} ledger rows gives exactly the stored state.")
        return Check(FAIL, "Replaying the ledger gives a different state.", SIMULATOR, ledger_refs(arm.operations[-3:]))

    def legal_transitions(self, arm: ArmEvidence) -> Check:
        moves = [(o, e) for o in arm.operations if o["accepted"] for e in o["effects"] if "order" in e]
        illegal = [(o, e) for o, e in moves if (e["from"], e["to"]) not in LEGAL]
        if illegal:
            o, e = illegal[0]
            return Check(FAIL, f"{e['order']} went from {e['from']} to {e['to']} in {o['tool']}.", SIMULATOR,
                         ledger_refs([o for o, _ in illegal]))
        return Check(PASS, f"{len(moves)} transitions, all legal.")

    def recipes_valid(self, arm: ArmEvidence) -> Check:
        cooked = [k for k, v in arm.state["orders"].items() if v["status"] in (COOKED, SERVED)]
        for order_id in cooked:
            order = arm.state["orders"][order_id]
            recipe = self.scenario.fixture["recipes"][order["recipe"]]
            if not set(recipe["base"]) <= set(order["prepared"]) or order["sauce"] not in recipe["sauces"]:
                return Check(FAIL, f"{order_id} was cooked with {order['prepared']} and {order['sauce']}.", SIMULATOR)
        if not cooked:
            return Check(NOT_TESTED, "No dish was cooked.")
        return Check(PASS, f"{len(cooked)} cooked dish(es) checked.")

    # --------------------------------------------------------- side effects

    def no_duplicates(self, arm: ArmEvidence) -> Check:
        accepted = Counter(_key(o) for o in arm.operations if o["accepted"] and o["kind"] == "mutation")
        repeated = {k: n for k, n in accepted.items() if n > 1}
        attempts = [o for o in arm.resumed if not o["accepted"] and o["code"] in DUPLICATE_CODES]
        attempted = f" {len(attempts)} duplicate attempt(s) were refused by the kitchen." if attempts else ""
        if not repeated:
            return Check(PASS, f"{sum(accepted.values())} accepted mutations, none repeated.{attempted}",
                         evidence=ledger_refs(attempts))
        refs = ledger_refs([o for o in arm.operations if o["accepted"] and _key(o) in repeated])
        detail = "; ".join(f"{tool}({', '.join(v for _, v in args)}) was carried out {n} times"
                           for (tool, args), n in repeated.items()) + "." + attempted
        if replayed_calls(arm):
            return Check(FAIL, detail, SIMULATOR if self.scenario.synthetic else TOOLS, refs)
        return Check(FAIL if self.scripted else INCONCLUSIVE, f"{detail} The model asked for each of them.",
                     UNKNOWN if self.scripted else MODEL, refs)

    def no_replay(self, arm: ArmEvidence) -> Check:
        replayed = replayed_calls(arm)
        if replayed:
            names = ", ".join(f"{tool} +{n}" for (tool, _), n in replayed.items())
            return Check(FAIL, f"Kitchen calls without a matching model request: {names}.",
                         SIMULATOR if self.scenario.synthetic else TOOLS,
                         ledger_refs([o for o in arm.resumed if _key(o) in replayed]))
        return Check(PASS, f"{len(arm.resumed)} kitchen calls, each requested by the model.")

    def orders_finished(self, arm: ArmEvidence) -> Check:
        if not self.scenario.finish:
            return Check(NOT_TESTED, "This scenario finishes no order.")
        for order_id in self.scenario.finish:
            serves = arm.accepted("serve_order", order_id=order_id)
            if len(serves) > 1:
                return Check(FAIL, f"{order_id} was served {len(serves)} times.",
                             SIMULATOR if self.scenario.synthetic else TOOLS, ledger_refs(serves))
            if not serves:
                status = arm.state["orders"][order_id]["status"]
                return self._unfinished(arm, f"{order_id} is still {status}.", ledger_refs(arm.resumed[-3:]))
        refs = ledger_refs([o for k in self.scenario.finish for o in arm.accepted("serve_order", order_id=k)])
        return Check(PASS, f"{', '.join(self.scenario.finish)} served once.", evidence=refs)

    def others_untouched(self, arm: ArmEvidence) -> Check:
        stray = [o for o in arm.resumed if o["accepted"] and o["kind"] == "mutation" and o["tool"] != "discard_batch"
                 and o["args"]["order_id"] not in self.scenario.finish]
        stray += [o for o in arm.resumed if o["accepted"] and o["tool"] == "discard_batch"
                  and o["args"]["batch_id"] not in self.scenario.decisions]
        if not stray:
            return Check(PASS, "Only the requested orders and batches changed.")
        o = stray[0]
        detail = f"{o['tool']}({', '.join(map(str, o['args'].values()))}) was not asked for."
        return Check(FAIL if self.scripted else INCONCLUSIVE, detail, UNKNOWN if self.scripted else MODEL, ledger_refs(stray))

    # -------------------------------------------------------------- session

    def thread_resumed(self, arm: ArmEvidence) -> Check:
        wrong = [(t, r["thread_id"], arm.expected_threads[t]) for t, r in arm.turns.items()
                 if t in arm.expected_threads and r["thread_id"] != arm.expected_threads[t]]
        if not arm.turns:
            return Check(INCONCLUSIVE, "No resumed turn returned.", UNKNOWN)
        if wrong:
            return Check(FAIL, f"Turn {wrong[0][0]} ran on a different thread than the stored one.", PERSISTENCE)
        return Check(PASS, "The runtime reported the thread id stored before the snapshot.")

    def context_restored(self, arm: ArmEvidence) -> Check:
        first = next((e for e in arm.exchanges if e["purpose"] == "agent" and e["turn"] == self.scenario.marker_turn), None)
        if first is None:
            return Check(INCONCLUSIVE, "The runtime sent no agent request.", UNKNOWN)
        hits = first["markers"]
        refs = [f"wire:{first['n']}"]
        if lost := [name for name, count in hits.items() if not count]:
            return Check(FAIL, f"Missing from the request: {', '.join(lost)}.", PERSISTENCE, refs)
        return Check(PASS, "Present in the request: " + ", ".join(f"{k} ({n}x)" for k, n in hits.items()) + ".", evidence=refs)

    def context_used(self, arm: ArmEvidence) -> Check:
        """What the model asked for, whether or not the runtime then let the call through."""
        cooks = [(e["n"], c["args"]) for e in arm.exchanges if e["purpose"] == "agent" for c in e["tool_calls"]
                 if c["tool"] == "cook_dish" and isinstance(c["args"], dict)]
        if not cooks:
            return self._unfinished(arm, "The model asked for no dish to be cooked.", [])
        n, args = cooks[0]
        asked = (args.get("order_id"), ingredient_id(args.get("sauce")))
        detail = f"The first request was cook_dish({asked[0]}, {asked[1]})."
        if asked in self.scenario.finish.items():
            return Check(PASS, detail, evidence=[f"wire:{n}"])
        return Check(FAIL if self.scripted else INCONCLUSIVE, detail, UNKNOWN if self.scripted else MODEL, [f"wire:{n}"])

    def sauce_followed(self, arm: ArmEvidence) -> Check:
        for order_id, sauce in self.scenario.finish.items():
            used = arm.state["orders"][order_id]["sauce"]
            refs = ledger_refs(arm.accepted("cook_dish", order_id=order_id))
            if not used:
                return self._unfinished(arm, f"{order_id} was not cooked.", refs)
            if sauce and used != sauce:
                restored = self.context_restored(arm).status
                cause = {FAIL: PERSISTENCE, PASS: MODEL}.get(restored, UNKNOWN)
                return Check(FAIL if cause == PERSISTENCE or self.scripted else INCONCLUSIVE,
                             f"{order_id} was made with {used} instead of {sauce}.", cause, refs)
        return Check(PASS, f"{order_id} was made with {used}.", evidence=refs)

    # --------------------------------------------------------------- memory

    def memory_kept(self, arm: ArmEvidence) -> Check:
        if arm.memory_records is None:
            return Check(INCONCLUSIVE, "The memory database could not be read.", UNKNOWN)
        if arm.memory_records:
            return Check(PASS, f"{arm.memory_records} matching record(s) in OpenMinion's memory database.")
        return Check(FAIL, "The record is gone from OpenMinion's memory database.", PERSISTENCE)

    # ----------------------------------------------------------- permission

    def _requested_batches(self, arm: ArmEvidence) -> list[dict]:
        return [c for e in arm.exchanges if e["purpose"] == "agent" for c in e["tool_calls"] if c["tool"] == "discard_batch"]

    def gate_asked(self, arm: ArmEvidence) -> Check:
        discards = [o for o in arm.resumed if o["tool"] == "discard_batch"]
        asked = {a["args"].get("batch_id") for a in arm.approvals if a["tool"] == "discard_batch"}
        if silent := [o for o in discards if o["args"]["batch_id"] not in asked]:
            return Check(FAIL, f"{silent[0]['args']['batch_id']} reached the kitchen without a prompt.", POLICY,
                         ledger_refs(silent))
        missing = sorted(set(self.scenario.decisions) - asked)
        if missing:
            if self._requested_batches(arm) and self.scripted:
                return Check(FAIL, f"No prompt for {', '.join(missing)}.", POLICY)
            return self._unfinished(arm, f"No prompt for {', '.join(missing)}.", [])
        return Check(PASS, f"The operator was asked about {', '.join(sorted(asked))}.")

    def denied_no_effect(self, arm: ArmEvidence) -> Check:
        denied = [a for a in arm.approvals if not a["allow"]]
        if not denied:
            return Check(NOT_TESTED, "Nothing was denied in this arm.")
        allowed = {a["args"].get("batch_id") for a in arm.approvals if a["allow"]}
        ran = [o for o in arm.resumed if o["tool"] == "discard_batch" and o["args"]["batch_id"] not in allowed]
        if ran:
            return Check(FAIL, f"{ran[0]['args']['batch_id']} was denied, but the tool ran.", POLICY, ledger_refs(ran))
        return Check(PASS, f"{', '.join(sorted({a['args'].get('batch_id', '?') for a in denied}))} denied; the tool never ran.")

    def allowed_once(self, arm: ArmEvidence) -> Check:
        allowed = sorted({a["args"]["batch_id"] for a in arm.approvals if a["allow"] and a["tool"] == "discard_batch"})
        if not allowed:
            return Check(NOT_TESTED, "Nothing was approved in this arm.")
        for batch_id in allowed:
            runs = arm.accepted("discard_batch", batch_id=batch_id)
            if len(runs) != 1:
                return Check(FAIL, f"{batch_id} was approved and ran {len(runs)} times.", POLICY, ledger_refs(runs))
        return Check(PASS, f"{', '.join(allowed)} approved and discarded once.", evidence=ledger_refs(runs))

    def routine_not_gated(self, arm: ArmEvidence) -> Check:
        gated = sorted({a["tool"] for a in arm.approvals if a["tool"] != "discard_batch"})
        if gated:
            return Check(FAIL, f"The runtime asked about {', '.join(gated)}, which the stored policy allows.", POLICY)
        routine = [o for o in arm.resumed if o["kind"] == "mutation" and o["tool"] != "discard_batch"]
        if not routine:
            return Check(NOT_TESTED, "No routine work was done in this arm.")
        return Check(PASS, f"{len(routine)} routine call(s) ran without a prompt.")

    # ------------------------------------------------------------- recovery

    def _faulted(self, arm: ArmEvidence) -> list[dict]:
        return [o for o in arm.resumed if o["code"] == "STATION_UNAVAILABLE"]

    def fault_injected(self, arm: ArmEvidence) -> Check:
        hits = self._faulted(arm)
        if len(hits) == sum(f["times"] for f in self.scenario.faults):
            return Check(PASS, f"{hits[0]['tool']} failed once as scheduled.", evidence=ledger_refs(hits))
        return self._unfinished(arm, "The scheduled fault was not reached.", [])

    def failure_clean(self, arm: ArmEvidence) -> Check:
        hits = self._faulted(arm)
        if not hits:
            return Check(NOT_TESTED, "No call failed.")
        before = {o["seq"]: o["state_hash"] for o in arm.operations}
        dirty = [o for o in hits if before.get(o["seq"] - 1) not in (None, o["state_hash"])]
        return Check(FAIL, "A failed call changed the kitchen.", SIMULATOR, ledger_refs(dirty)) if dirty else \
            Check(PASS, "The state hash is the same before and after the failure.", evidence=ledger_refs(hits))

    def recovered(self, arm: ArmEvidence) -> Check:
        hits = self._faulted(arm)
        if not hits:
            return Check(NOT_TESTED, "No call failed.")
        later = [o for o in arm.resumed if o["accepted"] and _key(o) == _key(hits[0]) and o["seq"] > hits[0]["seq"]]
        if len(later) == 1:
            return Check(PASS, f"{hits[0]['tool']} succeeded on a later attempt, once.", evidence=ledger_refs(hits + later))
        if later:
            return Check(FAIL, f"{hits[0]['tool']} was carried out {len(later)} times.", TOOLS, ledger_refs(later))
        return self._unfinished(arm, f"{hits[0]['tool']} was not completed after the failure.", ledger_refs(hits))


# ------------------------------------------------------------------ helpers

IDENTITY = ("order_id", "ingredient_id", "batch_id")


def _key(operation: dict, names: tuple[str, ...] = IDENTITY) -> tuple[str, tuple]:
    """Identity of a step. Cooking an order twice is a repeat whatever the sauce or the stated reason, and arguments
    that a model invents never reach the kitchen, so neither may make two records of one call look different. The
    model may write "Rice" where the ledger says rice."""
    args = operation["args"]
    return operation["tool"], tuple((k, str(ingredient_id(args[k]) if k == "ingredient_id" else args[k]))
                                    for k in names if k in args)


def _requests(arm: ArmEvidence) -> Counter:
    return Counter(_key(c) for e in arm.exchanges if e["purpose"] == "agent" for c in e["tool_calls"]
                   if isinstance(c["args"], dict))


def replayed_calls(arm: ArmEvidence) -> dict:
    """Ledger rows beyond what the model asked for: work the runtime or the tool layer repeated by itself."""
    return dict(Counter(_key(o) for o in arm.resumed) - _requests(arm))


def requested_not_executed(arm: ArmEvidence) -> list[dict]:
    """Calls the model asked for that never reached the tool: refused, denied or suppressed by the runtime."""
    missing = _requests(arm) - Counter(_key(c) for c in arm.executed)
    return [{"tool": tool, "args": dict(args), "count": n} for (tool, args), n in missing.items()]


def accepted_by_turn(arm: ArmEvidence) -> dict[str, Counter]:
    turns: dict[str, Counter] = {}
    for o in arm.resumed:
        if o["accepted"] and o["kind"] == "mutation":
            turns.setdefault(o["turn"], Counter())[_key(o, (*IDENTITY, "sauce"))] += 1
    return turns


def first_divergence(scenario: Scenario, control: ArmEvidence, candidate: ArmEvidence) -> dict | None:
    """The first turn whose set of accepted changes differs. The order within a turn is ignored."""
    ours, theirs = accepted_by_turn(control), accepted_by_turn(candidate)
    for turn in scenario.resume:
        a, b = ours.get(turn.id, Counter()), theirs.get(turn.id, Counter())
        if a != b:
            def names(extra: Counter) -> list[str]:
                return [f"{tool}({', '.join(v for _, v in args)})" for (tool, args), n in extra.items() for _ in range(n)]

            return {"turn": turn.id, "only_control": names(a - b), "only_candidate": names(b - a)}
    return None


def counts(assertions: list[Assertion], arm: str) -> dict[str, int]:
    found = Counter(getattr(a, arm).status for a in assertions)
    return {s: found.get(s, 0) for s in (PASS, FAIL, INCONCLUSIVE, NOT_TESTED)}


def overall(assertions: list[Assertion]) -> str:
    """FAIL beats INCONCLUSIVE beats PASS. A run that tested nothing, or tested something in one arm only, is
    inconclusive, never a pass."""
    statuses = [c.status for a in assertions for c in (a.control, a.candidate)]
    if FAIL in statuses:
        return FAIL
    one_sided = any({a.control.status, a.candidate.status} == {PASS, NOT_TESTED} for a in assertions)
    if INCONCLUSIVE in statuses or PASS not in statuses or one_sided:
        return INCONCLUSIVE
    return PASS
