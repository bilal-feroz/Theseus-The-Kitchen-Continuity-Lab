"""Versions, snapshots and the upgrade procedure, without starting a runtime."""

import sqlite3

import pytest

from theseus.config import UserFacingError
from theseus.runtime import client, envs, snapshot, upgrade
from theseus.runtime.snapshot import SnapshotError


@pytest.fixture
def home(tmp_path):
    """A small stand-in for a runtime home: one WAL database and one plain file."""
    root = tmp_path / "home"
    (root / "state").mkdir(parents=True)
    (root / "config.json").write_text("{}")
    with sqlite3.connect(root / "state" / "main.db") as db:
        db.execute("PRAGMA journal_mode = WAL")
        db.execute("CREATE TABLE t (v)")
        db.execute("INSERT INTO t VALUES ('before')")
    db.close()
    with sqlite3.connect(tmp_path / "world.db") as db:
        db.execute("CREATE TABLE w (v)")
    db.close()
    return root


def rows(path):
    db = sqlite3.connect(path)
    try:
        return [r[0] for r in db.execute("SELECT v FROM t")]
    finally:
        db.close()


def write(path, value):
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO t VALUES (?)", (value,))
    db.close()


def test_forks_are_equal_and_cannot_change_each_other_or_the_snapshot(home, tmp_path):
    copy = tmp_path / "snapshot"
    manifest = snapshot.take(home, tmp_path / "world.db", copy)
    control, _ = snapshot.fork(copy, manifest, tmp_path / "control")
    candidate, _ = snapshot.fork(copy, manifest, tmp_path / "candidate")
    original = snapshot.tree_hash(copy)
    assert snapshot.tree_hash(tmp_path / "control") == snapshot.tree_hash(tmp_path / "candidate") == original

    write(candidate / "state" / "main.db", "only in the candidate")
    assert rows(control / "state" / "main.db") == rows(home / "state" / "main.db") == ["before"]
    assert snapshot.tree_hash(copy) == original


def test_a_snapshot_contains_rows_that_are_still_in_the_wal(home, tmp_path):
    reader = sqlite3.connect(home / "state" / "main.db")  # an open connection keeps the WAL from being folded in
    write(home / "state" / "main.db", "in the wal")
    snapshot.take(home, tmp_path / "world.db", tmp_path / "snapshot")
    reader.close()
    assert rows(tmp_path / "snapshot" / "home" / "state" / "main.db") == ["before", "in the wal"]


def test_no_snapshot_while_a_writer_is_active(home, tmp_path):
    writer = sqlite3.connect(home / "state" / "main.db", isolation_level=None)
    writer.execute("BEGIN IMMEDIATE")
    with pytest.raises(SnapshotError, match="still has a writer"):
        snapshot.take(home, tmp_path / "world.db", tmp_path / "snapshot")
    writer.close()


@pytest.mark.parametrize("damage", ["change", "remove", "add"])
def test_a_damaged_snapshot_is_never_forked(home, tmp_path, damage):
    copy = tmp_path / "snapshot"
    manifest = snapshot.take(home, tmp_path / "world.db", copy)
    target = copy / "home" / "config.json"
    if damage == "change":
        target.write_text('{"changed": true}')
    elif damage == "remove":
        target.unlink()
    else:
        (copy / "home" / "extra.txt").write_text("x")
    with pytest.raises(SnapshotError):
        snapshot.fork(copy, manifest, tmp_path / "fork")
    assert not (tmp_path / "fork").exists()


def test_a_version_is_chosen_by_its_exact_release_number():
    assert envs.env_dir("0.1.25").name == "openminion-0.1.25"
    for bad in ("latest", "../0.1.25", "0.1", "0.1.25; rm"):
        with pytest.raises(UserFacingError) as error:
            envs.env_dir(bad)
        assert error.value.kind == "bad_version"


def test_an_environment_is_judged_by_what_it_contains(monkeypatch):
    monkeypatch.setattr(envs, "installed_version", lambda version: None)
    with pytest.raises(UserFacingError) as error:
        envs.require("0.1.25")
    assert error.value.kind == "missing_environment"
    monkeypatch.setattr(envs, "installed_version", lambda version: "0.1.24")
    with pytest.raises(UserFacingError) as error:
        envs.require("0.1.25")
    assert error.value.kind == "wrong_environment"


def test_a_worker_inherits_no_credentials(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENAI_API_KEY", "not-for-the-worker")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "not-for-the-worker")
    monkeypatch.setenv("OPENROUTER_API_KEY", "the-one-it-needs")
    env = envs.worker_environment(tmp_path, key_env="OPENROUTER_API_KEY")
    assert "not-for-the-worker" not in env.values()
    assert env["OPENROUTER_API_KEY"] == "the-one-it-needs"
    assert env["HOME"] == str(tmp_path)


def test_a_failed_migration_stops_the_upgrade(monkeypatch, home, tmp_path):
    class Broken:  # opens like a worker whose migration fails
        def __init__(self, *args, **kwargs): ...
        def open(self):
            raise client.WorkerFailure("open", "MigrationError", "no such column: revision")
        def kill(self): ...

    monkeypatch.setattr(envs, "require", lambda version: None)
    monkeypatch.setattr(upgrade, "Worker", Broken)
    seen = []
    with pytest.raises(upgrade.UpgradeFailed) as error:
        upgrade.upgrade(home, tmp_path / "world.db", "candidate", "0.1.24", "0.1.25", tmp_path / "log", on_step=seen.append)
    assert error.value.step == "migrate_on_first_open"
    assert [s["ok"] for s in seen] == [True, True, False]
