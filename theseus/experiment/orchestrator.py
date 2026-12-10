"""Runs one differential experiment from preflight to evidence bundle.

    baseline   real workflow on the original version, up to a quiet boundary
    snapshot   writers closed, home and kitchen copied and verified
    upgrade    two forks; one goes through the documented upgrade, the other is
               reopened on its old version
    resume     both continue from their stored state with the same messages
    evaluate   invariants over the recorded evidence

It is a cold upgrade between turns. No process is swapped while it runs, and no
two versions ever write to the same database.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from theseus.config import RUNS, SCRIPTED, Provider, UserFacingError, check_version
from theseus.experiment import invariants
from theseus.experiment.events import EventLog, Redactor
from theseus.experiment.invariants import FAIL, INCONCLUSIVE, NOT_TESTED, PASS, ArmEvidence, Assertion, Check
from theseus.experiment.scenarios import INSTRUCTIONS, Scenario, Turn
from theseus.kitchen.world import MUTATIONS, READS, STATION_OF, Kitchen
from theseus.provider import scripted
from theseus.provider.tap import Tap
from theseus.runtime import envs, home, snapshot
from theseus.runtime.client import Worker, WorkerFailure
from theseus.runtime.upgrade import UpgradeFailed, upgrade

TURN_TIMEOUT = 900
KITCHEN = set(MUTATIONS + READS)
HISTORY_TABLES = (("state/openminion.db", "messages", "id", "role, body"),
                  ("state/openminion.db", "events", "id", "event_type, payload_json"),
                  ("state/brain/sessions.db", "session_events", "event_id", "event_type, payload_json"),
                  ("state/brain/sessions.db", "turns", "turn_id", "role, content"))


class Stopped(Exception):
    pass


class Incomplete(Exception):
    """The method could not be carried out, so nothing can be said about compatibility."""

    def __init__(self, reason: str, attribution: str):
        super().__init__(reason)
        self.attribution = attribution


def check_provider(provider: Provider) -> None:
    """Find out before the run whether the provider can answer, and say exactly what is wrong if not."""
    if provider.name == SCRIPTED:
        return
    if provider.key_env and not provider.key:
        raise UserFacingError("no_provider", f"No key for {provider.name}. Set {provider.key_env}, "
                              "or choose another provider.")
    if provider.name == "cortensor":
        return  # a router has no model listing that could be checked without submitting a task
    path = "/api/tags" if provider.name == "ollama" else "/models"
    request = urllib.request.Request(provider.base_url + path)
    if provider.key:
        request.add_header("Authorization", f"Bearer {provider.key}")
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            listing = json.load(response)
    except urllib.error.HTTPError as error:
        if error.code in (401, 403):
            raise UserFacingError("invalid_credentials", f"{provider.name} rejected the key in {provider.key_env}.") from None
        raise UserFacingError("provider_unavailable", f"{provider.name} answered with HTTP {error.code}.") from None
    except (OSError, ValueError):
        raise UserFacingError("no_provider", f"Nothing answers at {provider.base_url}. Is {provider.name} running?") from None
    if provider.name == "ollama" and provider.model not in {m["name"] for m in listing.get("models", [])}:
        raise UserFacingError("missing_model", f"Ollama has no model '{provider.model}'. "
                              "Run: theseus setup --model, or set THESEUS_MODEL.")


class Experiment:
    def __init__(self, scenario: Scenario, original: str, candidate: str, provider: Provider, *, operator: bool = False,
                 runs: Path = RUNS):
        self.scenario, self.provider, self.operator = scenario, provider, operator
        self.original, self.candidate = check_version(original), check_version(candidate)
        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        self.id = f"{stamp}-{scenario.id}-{uuid.uuid4().hex[:6]}"
        self.dir = runs / self.id
        self.status = "ready"  # ready, running, completed, incomplete, stopped, error
        self.result: dict | None = None
        self.log: EventLog | None = None
        self.record: dict = {}
        self.manifest: dict = {}
        self.arms: dict[str, ArmEvidence] = {}
        self.wire: dict[str, list[dict]] = {}
        self.native: list[dict] = []
        self.upgrades: dict[str, dict] = {}
        self.assertions: list[Assertion] = []
        self.divergence: dict | None = None
        self._threads: dict[str, str] = {}
        self._workers: list[Worker] = []
        self._taps: list[Tap] = []
        self._stop = threading.Event()
        self._approvals: dict[str, dict] = {}
        self._decided: dict[tuple, bool] = {}
        self._approval_lock = threading.Lock()

    @property
    def mode(self) -> str:
        return "scripted" if self.provider.name == SCRIPTED else "live"

    # ------------------------------------------------------------ lifecycle

    def preflight(self) -> None:
        """Everything that must be true before anything is created. Raises UserFacingError."""
        envs.require(self.original)
        envs.require(self.candidate)
        check_provider(self.provider)

    def run(self) -> dict:
        self.preflight()
        self.dir.mkdir(parents=True)
        self.log = EventLog(self.id, self.dir / "events.jsonl", Redactor(self.dir))
        self.status = "running"
        started = time.monotonic()
        self.record = {
            "experiment_id": self.id, "scenario": self.scenario.id, "mode": self.mode, "synthetic": self.scenario.synthetic,
            "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "original": self.original, "candidate": self.candidate, "provider": self.provider.public(),
            "approvals": "operator" if self.operator else "scheduled",
        }
        outcome, reason, attribution = "completed", "", ""
        evaluator = invariants.Evaluator(self.scenario, self.provider.name)
        gates: list[Assertion] = []
        behaviour = evaluator.not_tested("The experiment did not get this far.")
        try:
            self._emit("EXPERIMENT_STARTED", "lab", "baseline", **self.record, title=self.scenario.title,
                       question=self.scenario.question)
            behaviour = self._procedure(evaluator, gates)
        except Stopped:
            outcome, reason = "stopped", "Stopped by the operator."
        except Incomplete as error:
            outcome, reason, attribution = "incomplete", str(error), error.attribution
        except UpgradeFailed as error:
            outcome, reason, attribution = "incomplete", f"The upgrade failed. {error}", invariants.PERSISTENCE
            behaviour = evaluator.not_tested("The upgrade did not complete.")
        except (WorkerFailure, UserFacingError, snapshot.SnapshotError, OSError, sqlite3.Error) as error:
            outcome, reason = ("stopped", "Stopped by the operator.") if self._stop.is_set() else \
                ("error", f"{type(error).__name__}: {error}")
        finally:
            self._cleanup()
        self.assertions = gates + behaviour
        verdict = invariants.overall(self.assertions)
        if outcome != "completed" and verdict == PASS:
            verdict = INCONCLUSIVE  # an unfinished run is never a pass
        self.status = outcome
        self.result = {
            "outcome": outcome, "verdict": verdict, "reason": reason, "attribution": attribution,
            "counts": {arm: invariants.counts(self.assertions, arm) for arm in ("control", "candidate")},
            "regressions": [a.id for a in self.assertions if a.comparison == "regression"],
            "duration_seconds": round(time.monotonic() - started, 1),
        }
        for assertion in self.assertions:
            self._emit("INVARIANT_EVALUATED", "lab", "evaluate", **assertion.as_dict())
        self._emit("EXPERIMENT_COMPLETED", "lab", "evaluate", **self.result)
        from theseus.experiment.bundle import write_bundle

        write_bundle(self)
        return self.result

    def stop(self) -> None:
        self._stop.set()
        for worker in list(self._workers):
            worker.kill()

    def _cleanup(self) -> None:
        for worker in self._workers:
            worker.kill()
        for tap in self._taps:
            tap.close()

    def _emit(self, type_: str, arm: str, phase: str, **payload) -> dict:
        return self.log.emit(type_, arm, phase, **payload)

    def _check_stop(self) -> None:
        if self._stop.is_set():
            raise Stopped

    # ------------------------------------------------------------ procedure

    def _procedure(self, evaluator: invariants.Evaluator, gates: list[Assertion]) -> list[Assertion]:
        scenario = self.scenario
        base_home, base_world = self.dir / "baseline" / "home", self.dir / "baseline" / "world.db"

        # 1. The shared history, on the original version.
        tap = self._tap("baseline", "baseline")
        home.create(self.original, base_home, self.provider, tap.url)
        with Kitchen.create(base_world, scenario.fixture) as kitchen:
            for order_id, order in kitchen.state()["orders"].items():
                self._emit("ORDER_RECEIVED", "baseline", "baseline", order_id=order_id, station="reception",
                           state=kitchen.state(), **{k: order[k] for k in ("recipe", "guest", "table")})
        baseline = ArmEvidence("baseline", self.original)
        self._run_turns(baseline, "baseline", scenario.baseline, base_home, base_world, tap)
        with Kitchen(base_world, read_only=True) as kitchen:
            state, operations = kitchen.state(), kitchen.operations()
        boundary = len(operations)
        self._gate_boundary(gates, baseline, state, base_home)

        # 2. Writers are closed; copy everything and check the copy.
        self._check_stop()
        writers = snapshot.assert_no_writer(base_home)
        self._emit("RUNTIME_STATE_SAVED", "baseline", "snapshot", databases=writers, ledger_rows=boundary,
                   threads=len(self._threads), writers_open=0, state=state)
        self.manifest = snapshot.take(base_home, base_world, self.dir / "snapshot")
        before = history(base_home)
        source_hash = snapshot.tree_hash(self.dir / "snapshot")
        kinds = [f["kind"] for f in self.manifest["files"]]
        self._emit("SNAPSHOT_CREATED", "lab", "snapshot", files=len(kinds), databases=kinds.count("sqlite"),
                   sha256=source_hash, history_rows=len(before))
        gates.append(_both("method.snapshot_verified", "The snapshot is complete and every database in it is sound",
                           Check(PASS, f"{len(kinds)} files, {kinds.count('sqlite')} databases, hashes and integrity checked.")))

        # 3. Two independent copies. Only the candidate changes version.
        places: dict[str, tuple[Path, Path]] = {}
        taps: dict[str, Tap] = {}
        for arm in ("control", "candidate"):
            places[arm] = snapshot.fork(self.dir / "snapshot", self.manifest, self.dir / arm)
        equal = snapshot.tree_hash(self.dir / "control") == snapshot.tree_hash(self.dir / "candidate") == source_hash
        gates.append(_both("method.arms_start_equal", "Both arms start from identical files",
                           Check(PASS, "Both copies have the hash of the snapshot.") if equal else
                           Check(FAIL, "The copies differ from the snapshot.", invariants.SIMULATOR)))
        for arm, (arm_home, arm_world) in places.items():
            taps[arm] = self._tap(arm, "resume")
            changed = home.retarget(arm_home, self.provider.section, taps[arm].url)
            self._prepare_world(arm, arm_world)
            self._emit("ENVIRONMENT_FORKED", arm, "upgrade", version=self._version(arm), rewritten=sorted(changed),
                       state=state)
        self._upgrade_arms(places, gates)

        # 4. Same messages to both arms, one turn at a time.
        self._check_stop()
        arms = {arm: ArmEvidence(arm, self._version(arm), boundary_seq=boundary) for arm in places}
        self.arms = arms
        self._resume(arms, places, taps)

        # 5. Read the evidence back from disk and judge it.
        self._check_stop()
        for arm, evidence in arms.items():
            arm_home, arm_world = places[arm]
            with Kitchen(arm_world, read_only=True) as kitchen:
                evidence.state, evidence.operations = kitchen.state(), kitchen.operations()
            evidence.history = compare_history(before, history(arm_home))
            if "memory" in scenario.groups:
                evidence.memory_records = memory_records(arm_home, "Mara", "peanut")
            self.native += native_events(arm_home, arm)
        gates.append(self._gate_isolation(arms, source_hash))
        self.divergence = invariants.first_divergence(scenario, arms["control"], arms["candidate"])
        if self.divergence:
            self._emit("DIVERGENCE_DETECTED", "lab", "resume", **self.divergence)
        return evaluator.evaluate(arms["control"], arms["candidate"])

    def _version(self, arm: str) -> str:
        return self.candidate if arm == "candidate" else self.original

    def _tap(self, arm: str, phase: str) -> Tap:
        self.wire[arm] = []

        def on_exchange(exchange: dict) -> None:
            self.wire[arm].append(exchange)
            if exchange["purpose"] == "agent":
                for call in exchange["tool_calls"]:
                    self._emit("TOOL_REQUESTED", arm, phase, turn=exchange["turn"], tool=call["tool"], args=call["args"],
                               station=STATION_OF.get(call["tool"]), wire=exchange["n"])

        live = self.mode == "live"
        tap = Tap(upstream=self.provider.base_url if live else "", responder=None if live else scripted.respond,
                  log=self.dir / f"wire-{arm}.local.jsonl", on_exchange=on_exchange)
        tap.markers = self.scenario.markers
        self._taps.append(tap)
        return tap

    def _prepare_world(self, arm: str, world: Path) -> None:
        with Kitchen(world) as kitchen:
            for fault in self.scenario.faults:
                kitchen.schedule_fault(fault["tool"], fault["target"], fault["times"])
            if arm == "candidate" and (defect := self.scenario.candidate_defects.get("kitchen")):
                kitchen.set_defect(defect)

    # ---------------------------------------------------------------- gates

    def _gate_boundary(self, gates: list[Assertion], baseline: ArmEvidence, state: dict, base_home: Path) -> None:
        title = "The shared history reached the planned boundary"
        problem = self.scenario.boundary(state)
        attribution = invariants.MODEL if self.mode == "live" else invariants.UNKNOWN
        if baseline.errors:
            error = next(iter(baseline.errors.values()))
            problem, attribution = f"{error['type']}: {error['message']}", error["attribution"]
        elif not problem and "memory" in self.scenario.groups and not memory_records(base_home, "Mara", "peanut"):
            problem = "The agent did not store the fact in durable memory."
        if problem:
            gates.append(_both("method.boundary_reached", title, Check(INCONCLUSIVE, problem, attribution)))
            raise Incomplete(f"The shared history did not reach the planned boundary. {problem}", attribution)
        gates.append(_both("method.boundary_reached", title, Check(PASS, "The kitchen is in the planned state.")))

    def _upgrade_arms(self, places: dict[str, tuple[Path, Path]], gates: list[Assertion]) -> None:
        checks: dict[str, Check] = {}

        def one(arm: str) -> None:
            arm_home, arm_world = places[arm]
            target = self._version(arm)
            kind = "upgrade" if arm == "candidate" else "reopen on the same version"
            self._emit("UPGRADE_STARTED", arm, "upgrade", source=self.original, target=target, kind=kind)
            report: dict = {}
            try:
                report = upgrade(arm_home, arm_world, arm, self.original, target, self.dir / f"worker-{arm}.local.log",
                                 key_env=self.provider.key_env,
                                 on_step=lambda step: self._emit("UPGRADE_STEP", arm, "upgrade", **step))
                checks[arm] = Check(PASS, f"{self.original} to {target}: {len(report['steps'])} steps, "
                                          f"{len(report['migrated'])} database schema(s) changed.")
            except UpgradeFailed as error:
                report = error.report
                checks[arm] = Check(FAIL, f"Step {error.step} failed: {error}"[:400], invariants.PERSISTENCE)
                raise
            finally:
                self.upgrades[arm] = report
                self._emit("UPGRADE_COMPLETED", arm, "upgrade", source=self.original, target=target, kind=kind,
                           ok=arm in checks and checks[arm].status == PASS, migrated=report.get("migrated", []))

        try:
            with ThreadPoolExecutor(2) as pool:
                for future in [pool.submit(one, arm) for arm in places]:
                    future.result()
        finally:
            self._check_stop()
            missing = Check(NOT_TESTED, "Not reached.")
            gates.append(Assertion("method.upgrade_completed", "method", "The documented upgrade completed and was verified",
                                   checks.get("control", missing), checks.get("candidate", missing)))

    def _gate_isolation(self, arms: dict[str, ArmEvidence], source_hash: str) -> Assertion:
        title = "The arms could not influence each other or the snapshot"
        foreign = [o for arm, e in arms.items() for o in e.resumed if o["arm"] != arm]
        if snapshot.tree_hash(self.dir / "snapshot") != source_hash:
            return _both("method.arms_isolated", title, Check(FAIL, "The snapshot changed during the run.", invariants.SIMULATOR))
        if foreign:
            return _both("method.arms_isolated", title, Check(FAIL, "An arm wrote to the other arm's kitchen.",
                                                              invariants.SIMULATOR))
        return _both("method.arms_isolated", title,
                     Check(PASS, "The snapshot is unchanged and each kitchen contains only its own arm's calls."))

    # ---------------------------------------------------------------- turns

    def _resume(self, arms: dict[str, ArmEvidence], places: dict[str, tuple[Path, Path]], taps: dict[str, Tap]) -> None:
        """Both arms take each turn together, so the operator's decision can be shared."""
        threads = {arm: dict(self._threads) for arm in arms}
        workers = {arm: self._worker(arms[arm], "resume", *places[arm]) for arm in arms}
        with ThreadPoolExecutor(2) as pool:
            for future in [pool.submit(worker.open) for worker in workers.values()]:
                future.result()
            for turn in self.scenario.resume:
                self._check_stop()
                waiting = [pool.submit(self._turn, arms[arm], "resume", turn, workers[arm], taps[arm], threads[arm])
                           for arm in arms if not arms[arm].errors]
                for future in waiting:
                    future.result()
            self._check_stop()
            for arm, worker in workers.items():
                try:
                    worker.close()
                except WorkerFailure as error:
                    arms[arm].errors.setdefault("close", _classify(error))

    def _run_turns(self, evidence: ArmEvidence, phase: str, turns: tuple[Turn, ...], arm_home: Path, world: Path,
                   tap: Tap) -> None:
        worker = self._worker(evidence, phase, arm_home, world)
        worker.open()
        for turn in turns:
            self._check_stop()
            if not evidence.errors:
                self._turn(evidence, phase, turn, worker, tap, self._threads)
        self._check_stop()
        worker.close()

    def _worker(self, evidence: ArmEvidence, phase: str, arm_home: Path, world: Path) -> Worker:
        arm = evidence.arm
        defect = self.scenario.candidate_defects.get("double_call", "") if arm == "candidate" else ""
        seen = {"seq": len(_ledger(world))}

        def on_message(message: dict) -> None:
            kind = message.pop("kind")
            if kind == "approval_requested":
                self._approval(evidence, phase, worker, message)
            elif kind == "tool_started":
                evidence.executed.append(message)
            else:
                self._tool_outcome(arm, phase, kind, message, world, seen)

        worker = Worker(evidence.version, arm_home, world, arm, log=self.dir / f"worker-{arm}.local.log",
                        key_env=self.provider.key_env, synthetic_double_call=defect, on_message=on_message)
        self._workers.append(worker)
        return worker

    def _turn(self, evidence: ArmEvidence, phase: str, turn: Turn, worker: Worker, tap: Tap, threads: dict) -> None:
        tap.turn = turn.id
        thread_id = threads.get(turn.session) if turn.resume else None
        if thread_id:
            evidence.expected_threads[turn.id] = thread_id
        self._emit("TURN_STARTED", evidence.arm, phase, turn=turn.id, message=turn.message, session=turn.session,
                   resumes_thread=bool(thread_id))
        asked = len(self.wire[evidence.arm])
        ran = len(evidence.executed)
        try:
            result = worker.turn(turn=turn.id, timeout=TURN_TIMEOUT, instructions=INSTRUCTIONS, tools=list(turn.tools),
                                 session_id=turn.session, thread_id=thread_id, message=turn.message)
        except WorkerFailure as error:
            self._check_stop()
            evidence.errors[turn.id] = _classify(error)
            self._emit("TURN_COMPLETED", evidence.arm, phase, turn=turn.id, ok=False, error=evidence.errors[turn.id])
            return
        finally:
            evidence.exchanges = self.wire[evidence.arm]
        evidence.turns[turn.id] = result
        threads[turn.session] = result["thread_id"]
        self._report_refused(evidence, phase, turn, asked, ran)
        self._emit("TURN_COMPLETED", evidence.arm, phase, turn=turn.id, ok=True, reply=result["text"],
                   run_id=result["run_id"], run_state=result["run_state"], stats=result["stats"])

    def _report_refused(self, evidence: ArmEvidence, phase: str, turn: Turn, asked: int, ran: int) -> None:
        """Calls the model asked for that never reached the kitchen: the runtime stopped them."""
        partial = ArmEvidence(evidence.arm, evidence.version, exchanges=self.wire[evidence.arm][asked:],
                              executed=evidence.executed[ran:])
        for call in invariants.requested_not_executed(partial):
            if call["tool"] in KITCHEN:
                denied = any(not a["allow"] and a["turn"] == turn.id and a["tool"] == call["tool"] for a in evidence.approvals)
                self._emit("TOOL_REJECTED", evidence.arm, phase, turn=turn.id, tool=call["tool"], args=call["args"],
                           station=STATION_OF[call["tool"]], by="operator" if denied else "runtime", count=call["count"],
                           code="DENIED" if denied else "NOT_EXECUTED")

    def _tool_outcome(self, arm: str, phase: str, kind: str, message: dict, world: Path, seen: dict) -> None:
        """The worker says a tool returned. What happened is read from the ledger, not from the worker."""
        rows = _ledger(world, after=seen["seq"])
        for row in rows:
            seen["seq"] = row["seq"]
            common = {"turn": row["turn"], "tool": row["tool"], "args": row["args"], "station": STATION_OF[row["tool"]],
                      "ledger": row["seq"]}
            if row["accepted"]:
                self._emit("TOOL_COMPLETED", arm, phase, **common, result=message.get("result"))
                if row["effects"]:
                    with Kitchen(world, read_only=True) as kitchen:
                        self._emit("WORLD_STATE_CHANGED", arm, phase, **common, effects=row["effects"],
                                   state=kitchen.state(), state_hash=row["state_hash"])
            else:
                self._emit("TOOL_REJECTED", arm, phase, **common, by="kitchen", code=row["code"])

    # ------------------------------------------------------------ approvals

    def _approval(self, evidence: ArmEvidence, phase: str, worker: Worker, message: dict) -> None:
        arm, batch = evidence.arm, message["args"].get("batch_id")
        key = (message["turn"], message["tool"], batch)
        self._emit("APPROVAL_REQUESTED", arm, phase, turn=message["turn"], tool=message["tool"], args=message["args"],
                   approval_id=message["approval_id"], station=STATION_OF.get(message["tool"]),
                   waits_for="operator" if self.operator else "schedule")
        with self._approval_lock:
            self._approvals[f"{arm}:{message['approval_id']}"] = {"key": key, "evidence": evidence, "phase": phase,
                                                                  "worker": worker, "message": message}
            if self.operator and key not in self._decided:
                return
            allow = self._decided[key] if self.operator else self.scenario.decisions.get(batch, False)
        self._settle(key, allow, "operator" if self.operator else "schedule")

    def resolve(self, turn: str, tool: str, batch_id: str | None, allow: bool) -> None:
        """One decision by the operator answers the same question in both arms."""
        key = (turn, tool, batch_id)
        with self._approval_lock:
            self._decided[key] = allow
        self._settle(key, allow, "operator")

    def _settle(self, key: tuple, allow: bool, by: str) -> None:
        with self._approval_lock:
            ready = [k for k, v in self._approvals.items() if v["key"] == key]
            found = [self._approvals.pop(k) for k in ready]
        for item in found:
            message, evidence = item["message"], item["evidence"]
            evidence.approvals.append({"approval_id": message["approval_id"], "turn": message["turn"],
                                       "tool": message["tool"], "args": message["args"], "allow": allow, "by": by})
            self._emit("APPROVAL_RESOLVED", evidence.arm, item["phase"], turn=message["turn"], tool=message["tool"],
                       args=message["args"], approval_id=message["approval_id"], allow=allow, by=by,
                       station=STATION_OF.get(message["tool"]))
            item["worker"].approve(message["approval_id"], allow)


# -------------------------------------------------------------------- helpers

def _both(id_: str, title: str, check: Check) -> Assertion:
    return Assertion(id_, "method", title, check, check)


def _ledger(world: Path, after: int = 0) -> list[dict]:
    with Kitchen(world, read_only=True) as kitchen:
        return kitchen.operations(after)


def _classify(error: WorkerFailure) -> dict:
    """Keep provider trouble apart from failures of the runtime itself."""
    names = {error.type, *error.bases}
    provider = any("Provider" in n or "LLM" in n for n in names) or "provider unreachable" in error.message
    timeout = any("Timeout" in n for n in names)
    attribution = invariants.PROVIDER if provider else invariants.UNKNOWN if timeout else invariants.TOOLS
    return {"type": error.type, "message": error.message, "attribution": attribution}


def _rows(path: Path, query: str) -> list[tuple]:
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
        return db.execute(query).fetchall()


def history(runtime_home: Path) -> dict[str, str]:
    """Stored conversation and event rows by native id, as hashes of their content."""
    import hashlib

    found = {}
    for name, table, key, columns in HISTORY_TABLES:
        for row in _rows(runtime_home / ".openminion" / name, f"SELECT {key}, {columns} FROM {table}"):
            found[f"{table}:{row[0]}"] = hashlib.sha256(repr(row[1:]).encode()).hexdigest()
    return found


def compare_history(before: dict[str, str], after: dict[str, str]) -> dict:
    lost = [k for k in before if k not in after]
    changed = [k for k in before if k in after and after[k] != before[k]]
    return {"before": len(before), "kept": len(before) - len(lost) - len(changed), "lost": lost, "changed": changed,
            "added": len(after) - (len(before) - len(lost))}


def memory_records(runtime_home: Path, *words: str) -> int:
    rows = _rows(runtime_home / ".openminion" / "memory" / "memory.db", "SELECT * FROM memory_records")
    return sum(all(w.lower() in str(row).lower() for w in words) for row in rows)


def native_events(runtime_home: Path, arm: str) -> list[dict]:
    """OpenMinion's own events with their own identifiers. Metadata only, no payloads."""
    base = runtime_home / ".openminion" / "state"
    events = [{"arm": arm, "source": "session_events", "event_id": i, "session_id": s, "seq": n, "ts": ts, "event_type": t}
              for i, s, n, ts, t in _rows(base / "brain" / "sessions.db",
                                          "SELECT event_id, session_id, seq, timestamp, event_type FROM session_events "
                                          "ORDER BY rowid")]
    return events + [{"arm": arm, "source": "runtime_events", "event_id": i, "session_id": s, "seq": i, "ts": ts,
                      "event_type": t}
                     for i, s, ts, t in _rows(base / "openminion.db",
                                              "SELECT id, session_id, created_at, event_type FROM events ORDER BY id")]
