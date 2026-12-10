"""Whole experiments with the real OpenMinion SDK in both versions. The model is replaced by the scripted policy.

They need `theseus setup` and take about a minute each. Leave them out with: pytest -m "not sdk"
"""

import json
import sqlite3
import threading
from contextlib import closing

import pytest

from theseus import config
from theseus.experiment import bundle
from theseus.experiment.invariants import FAIL, INCONCLUSIVE, NOT_TESTED, PASS
from theseus.experiment.orchestrator import Experiment
from theseus.experiment.scenarios import SCENARIOS
from theseus.runtime import envs

POLICY_DB = ".openminion/policy/policy.db"
VERSIONS = (config.DEFAULT_ORIGINAL, config.DEFAULT_CANDIDATE)
BY_ID = {s.id: s for s in SCENARIOS}
pytestmark = [pytest.mark.sdk, pytest.mark.skipif(
    any(envs.installed_version(v) != v for v in VERSIONS), reason="run `theseus setup` first")]


def experiment(scenario, runs):
    return Experiment(BY_ID[scenario], *VERSIONS, config.provider(config.SCRIPTED), runs=runs)


def test_a_workflow_survives_the_upgrade_in_the_real_sdk(tmp_path):
    run = experiment("permission-integrity", tmp_path)
    result = run.run()
    assert (result["outcome"], result["verdict"]) == ("completed", PASS)
    assert result["counts"]["control"] == result["counts"]["candidate"]

    # Both arms really ran their own version, and only the candidate was upgraded.
    opened = {arm: next(s for s in r["steps"] if s["step"] == "migrate_on_first_open")["detail"]["versions"]["openminion"]
              for arm, r in run.upgrades.items()}
    assert opened == {"control": VERSIONS[0], "candidate": VERSIONS[1]}

    # The operator's answers were obeyed in the kitchen, not only in the conversation.
    for arm in run.arms.values():
        assert {k: b["status"] for k, b in arm.state["batches"].items()} == {"BATCH-7": "stored", "BATCH-9": "discarded"}

    folder = run.dir / "bundle"
    assert {p.name for p in folder.iterdir()} == set(bundle.FILES)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["mode"] == "scripted"
    assert "SCRIPTED POLICY (no model)" in (folder / "report.md").read_text(encoding="utf-8")
    assert all(manifest["dependencies"][v]["openminion"] == v for v in VERSIONS)
    assert str(tmp_path) not in "".join(p.read_text(encoding="utf-8") for p in folder.iterdir())


def test_the_planted_defect_is_found_in_the_candidate_only(tmp_path):
    run = experiment("synthetic-double-serve", tmp_path)
    result = run.run()
    assert result["verdict"] == FAIL
    assert result["counts"]["control"][FAIL] == 0
    assert "effects.no_replayed_call" in result["regressions"]
    assert run.divergence["only_candidate"] == ["serve_order(C-2)"]


def test_a_failed_migration_never_ends_in_a_pass(tmp_path, monkeypatch):
    run = experiment("side-effects", tmp_path)
    prepare = run._prepare_world

    def damage(arm, world):
        prepare(arm, world)
        if arm == "candidate":
            with closing(sqlite3.connect(run.dir / "candidate" / "home" / POLICY_DB)) as db, db:
                db.execute("UPDATE alembic_version SET version_num = 'from_another_branch'")

    monkeypatch.setattr(run, "_prepare_world", damage)
    result = run.run()
    assert (result["outcome"], result["verdict"]) == ("incomplete", FAIL)
    gate = next(a for a in run.assertions if a.id == "method.upgrade_completed")
    assert (gate.control.status, gate.candidate.status) == (PASS, FAIL)
    assert {a.candidate.status for a in run.assertions if a.group != "method"} == {NOT_TESTED}


def test_a_stopped_experiment_has_no_verdict(tmp_path):
    run = experiment("side-effects", tmp_path)
    threading.Timer(12, run.stop).start()
    result = run.run()
    assert (result["outcome"], result["verdict"]) == ("stopped", INCONCLUSIVE)
    assert run.log.events[-1]["type"] == "EXPERIMENT_COMPLETED"
