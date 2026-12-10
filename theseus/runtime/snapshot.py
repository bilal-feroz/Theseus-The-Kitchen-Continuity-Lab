"""Snapshot manager: consistent copies of a closed runtime home and its kitchen.

Databases are copied with SQLite's online backup API, as the OpenMinion upgrade
guide asks, so a WAL that was not checkpointed yet is included. Everything else
is copied byte for byte. The manifest describes both.
"""

from __future__ import annotations

import hashlib
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

MAGIC = b"SQLite format 3\x00"
SIDECARS = ("-wal", "-shm", "-journal")
HOME, WORLD = "home", "world.db"


class SnapshotError(Exception):
    pass


def sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def is_database(path: Path) -> bool:
    with path.open("rb") as handle:
        return handle.read(16) == MAGIC


def files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file() and not p.name.endswith(SIDECARS))


def databases(root: Path) -> list[Path]:
    """Live databases of a home. OpenMinion's own `.bak` copies are not opened by the runtime."""
    return [p for p in files(root) if not any(part.endswith(".bak") for part in p.parts) and is_database(p)]


def describe_database(path: Path) -> dict:
    """Integrity and schema position of one database, read without changing it."""
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
        tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
        schema: dict[str, str] = {}
        if "migrations" in tables:
            row = db.execute("SELECT version, name FROM migrations ORDER BY version DESC LIMIT 1").fetchone()
            schema["migrations"] = f"{row[0]} {row[1]}" if row else "none"
        if "alembic_version" in tables:
            row = db.execute("SELECT version_num FROM alembic_version").fetchone()
            schema["alembic"] = row[0] if row else "none"
        if "om_meta" in tables:
            schema |= {k: str(v) for k, v in db.execute("SELECT key, value FROM om_meta WHERE key LIKE 'schema%'")}
        definition = "\n".join(r[0] or "" for r in db.execute("SELECT sql FROM sqlite_master ORDER BY type, name"))
        return {"integrity": db.execute("PRAGMA integrity_check").fetchone()[0], "tables": len(tables),
                "schema": schema, "definition_sha256": hashlib.sha256(definition.encode()).hexdigest()}


def describe_home(home: Path) -> dict[str, dict]:
    return {p.relative_to(home).as_posix(): describe_database(p) for p in databases(home)}


def assert_no_writer(root: Path) -> int:
    """Take and release the write lock of every database. Fails if a writer is still there."""
    found = databases(root)
    for path in found:
        with closing(sqlite3.connect(path, timeout=2, isolation_level=None)) as db:
            try:
                db.execute("BEGIN IMMEDIATE")
                db.execute("ROLLBACK")
            except sqlite3.OperationalError as error:
                raise SnapshotError(f"{path.name} still has a writer: {error}") from error
    return len(found)


def _copy_database(source: Path, target: Path) -> None:
    with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(target)) as dst:
        src.backup(dst)
        dst.execute("PRAGMA journal_mode = DELETE")


def take(home: Path, world: Path, target: Path) -> dict:
    """Copy a closed home and its kitchen to `target` and describe every file."""
    if target.exists():
        raise SnapshotError(f"{target} already exists")
    assert_no_writer(home)
    entries = []
    for source in [*files(home), world]:
        relative = Path(WORLD) if source == world else Path(HOME) / source.relative_to(home)
        copy = target / relative
        copy.parent.mkdir(parents=True, exist_ok=True)
        entry: dict = {"path": relative.as_posix()}
        if is_database(source):
            _copy_database(source, copy)
            entry |= {"kind": "sqlite", **describe_database(copy)}
        else:
            shutil.copyfile(source, copy)
            entry["kind"] = "file"
        entries.append(entry | {"bytes": copy.stat().st_size, "sha256": sha256(copy)})
    manifest = {"format": 1, "method": "sqlite online backup; byte copy for other files", "files": entries}
    verify(target, manifest)
    return manifest


def verify(snapshot: Path, manifest: dict) -> None:
    """Every file present, unchanged, and every database sound. Nothing extra."""
    expected = {e["path"]: e for e in manifest["files"]}
    present = {p.relative_to(snapshot).as_posix(): p for p in files(snapshot)}
    if missing := sorted(expected.keys() - present.keys()):
        raise SnapshotError(f"missing from the snapshot: {', '.join(missing[:5])}")
    if extra := sorted(present.keys() - expected.keys()):
        raise SnapshotError(f"not in the manifest: {', '.join(extra[:5])}")
    for name, entry in expected.items():
        if sha256(present[name]) != entry["sha256"]:
            raise SnapshotError(f"{name} does not match its recorded hash")
        if entry["kind"] == "sqlite" and entry["integrity"] != "ok":
            raise SnapshotError(f"{name} failed its integrity check: {entry['integrity']}")


def fork(snapshot: Path, manifest: dict, target: Path) -> tuple[Path, Path]:
    """Make one independent copy of a verified snapshot. Returns its home and kitchen."""
    verify(snapshot, manifest)
    if target.exists():
        raise SnapshotError(f"{target} already exists")
    shutil.copytree(snapshot, target)
    verify(target, manifest)
    return target / HOME, target / WORLD


def tree_hash(root: Path) -> str:
    """One hash for a directory, used to show that something was not touched."""
    digest = hashlib.sha256()
    for path in files(root):
        digest.update(f"{path.relative_to(root).as_posix()}\0{sha256(path)}\n".encode())
    return digest.hexdigest()
