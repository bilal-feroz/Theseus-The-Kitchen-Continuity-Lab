"""The event stream of one experiment. The UI, the CLI and the bundle all read this and nothing else."""

from __future__ import annotations

import json
import os
import queue
import re
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

TYPES = frozenset("""
EXPERIMENT_STARTED ORDER_RECEIVED TURN_STARTED TURN_COMPLETED TOOL_REQUESTED TOOL_COMPLETED TOOL_REJECTED
APPROVAL_REQUESTED APPROVAL_RESOLVED WORLD_STATE_CHANGED RUNTIME_STATE_SAVED SNAPSHOT_CREATED ENVIRONMENT_FORKED
UPGRADE_STARTED UPGRADE_STEP UPGRADE_COMPLETED INVARIANT_EVALUATED DIVERGENCE_DETECTED EXPERIMENT_COMPLETED
""".split())

_SECRET_NAME = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL)", re.IGNORECASE)
_SECRET_SHAPE = re.compile(r"\b(?:sk|pk|rk|gsk|hf|ghp|gho|xox[abp])[-_][A-Za-z0-9_-]{12,}|Bearer\s+[A-Za-z0-9._~+/-]{8,}")


class Redactor:
    """Removes credentials and local paths from anything that leaves the run directory."""

    def __init__(self, run_dir: Path):
        secrets = {v for k, v in os.environ.items() if _SECRET_NAME.search(k) and len(v) >= 8}
        self._replace = [(s, "[redacted]") for s in sorted(secrets, key=len, reverse=True)]
        for path, label in ((run_dir, "<run>"), (Path.cwd(), "<cwd>"), (Path.home(), "<home>")):
            for form in {str(path), path.as_posix(), str(path).replace("\\", "\\\\")}:
                self._replace.append((form, label))

    def text(self, value: str) -> str:
        for secret, label in self._replace:
            value = value.replace(secret, label)
        return _SECRET_SHAPE.sub("[redacted]", value)

    def __call__(self, value):
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, dict):
            return {self.text(str(k)): self(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self(v) for v in value]
        return value


class EventLog:
    def __init__(self, experiment_id: str, path: Path, redact: Redactor):
        self.experiment_id, self.path, self.redact = experiment_id, path, redact
        self.events: list[dict] = []
        self._started = time.monotonic()
        self._lock = threading.Lock()
        self._subscribers: list[queue.Queue] = []

    def emit(self, type_: str, arm: str, phase: str, **payload) -> dict:
        """`arm` is lab, baseline, control or candidate. `turn` in the payload aligns the arms."""
        if type_ not in TYPES:
            raise ValueError(f"unknown event type {type_}")
        with self._lock:
            event = {"seq": len(self.events) + 1, "type": type_, "arm": arm, "phase": phase,
                     "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
                     "t": round(time.monotonic() - self._started, 3), "experiment_id": self.experiment_id,
                     **self.redact(payload)}
            self.events.append(event)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(event, ensure_ascii=False) + "\n")
            for subscriber in self._subscribers:
                subscriber.put(event)
        return event

    def subscribe(self, after: int = 0) -> queue.Queue:
        """A queue that first receives the events after `after`, then every new one."""
        channel: queue.Queue = queue.Queue()
        with self._lock:
            for event in self.events[after:]:
                channel.put(event)
            self._subscribers.append(channel)
        return channel

    def unsubscribe(self, channel: queue.Queue) -> None:
        with self._lock:
            if channel in self._subscribers:
                self._subscribers.remove(channel)
