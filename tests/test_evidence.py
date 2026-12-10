"""What leaves the machine, and whether recorded verdicts follow from recorded evidence."""

import json

import pytest

from theseus.config import EVIDENCE
from theseus.experiment import bundle, invariants
from theseus.experiment.events import EventLog, Redactor
from theseus.experiment.invariants import Assertion, Check

RECORDED = sorted(p.parent for p in EVIDENCE.glob("*/manifest.json"))


def test_credentials_and_local_paths_are_removed(monkeypatch, tmp_path):
    monkeypatch.setenv("SOME_API_KEY", "plain-looking-value-123")
    redact = Redactor(tmp_path)
    shaped = "sk-" + "a1B2" * 6
    found = redact({"a": f"key {shaped}", "b": ["Bearer abcdefgh12345678", "plain-looking-value-123"], str(tmp_path): 1,
                    "path": f"{tmp_path / 'home'}"})
    text = json.dumps(found)
    for secret in (shaped, "abcdefgh12345678", "plain-looking-value-123", tmp_path.name):
        assert secret not in text


def test_events_are_numbered_stored_and_delivered_once(tmp_path):
    log = EventLog("x", tmp_path / "events.jsonl", Redactor(tmp_path))
    log.emit("EXPERIMENT_STARTED", "lab", "baseline")
    channel = log.subscribe(after=0)
    log.emit("TURN_STARTED", "control", "resume", turn="r1", message="Grüße")
    assert [channel.get_nowait()["seq"], channel.get_nowait()["seq"]] == [1, 2]
    assert channel.empty()
    stored = [json.loads(line) for line in (tmp_path / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert stored == log.events
    with pytest.raises(ValueError):
        log.emit("AGENT_WAS_GREAT", "lab", "evaluate")


def test_a_bundle_is_only_found_by_a_plain_id():
    assert bundle.locate("../../etc") is None
    assert bundle.locate("no-such-run") is None


@pytest.mark.parametrize("folder", RECORDED, ids=lambda p: p.name)
def test_a_recorded_verdict_follows_from_its_assertions(folder):
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert not [name for name in bundle.FILES if not (folder / name).exists()]
    assertions = [Assertion(a["id"], a["group"], a["title"], Check(**a["control"]), Check(**a["candidate"]))
                  for a in json.loads((folder / "assertions.json").read_text(encoding="utf-8"))]
    result = manifest["result"]
    if result["outcome"] == "completed":
        assert invariants.overall(assertions) == result["verdict"]
    assert {arm: invariants.counts(assertions, arm) for arm in ("control", "candidate")} == result["counts"]
    events = [json.loads(line) for line in (folder / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert events[-1]["type"] == "EXPERIMENT_COMPLETED"
    assert events[-1]["verdict"] == result["verdict"]
    assert [e["seq"] for e in events] == list(range(1, len(events) + 1))


@pytest.mark.parametrize("folder", RECORDED, ids=lambda p: p.name)
def test_recorded_evidence_contains_no_local_paths_or_raw_traffic(folder):
    assert {p.name for p in folder.iterdir()} <= set(bundle.FILES)
    for path in folder.iterdir():
        text = path.read_text(encoding="utf-8")
        assert "Users\\" not in text and "/Users/" not in text and "/home/" not in text.replace("<run>", "")
