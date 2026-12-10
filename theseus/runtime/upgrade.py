"""The documented cold upgrade, applied to a fork.

OpenMinion's guide (docs/runtime-database-upgrades.md) asks for: stop every
writer, keep a backup, switch every process to the new package, start one so it
applies the migrations, then verify. The control arm goes through the same
steps with its version unchanged, so both arms are opened and closed equally
often before the agent resumes.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path

from theseus.config import UserFacingError
from theseus.runtime import envs, snapshot
from theseus.runtime.client import Worker, WorkerFailure
from theseus.runtime.home import MAIN_DB


class UpgradeFailed(Exception):
    def __init__(self, step: str, message: str, report: dict):
        super().__init__(f"{step}: {message}")
        self.step, self.report = step, report


def upgrade(home: Path, world: Path, arm: str, source: str, target: str, log: Path, *, key_env: str = "",
            on_step: Callable[[dict], None] = lambda step: None) -> dict:
    report: dict = {"arm": arm, "from": source, "to": target, "steps": [],
                    "schema_before": snapshot.describe_home(home)}

    def step(name: str, action: Callable[[], dict]) -> None:
        started = time.monotonic()
        entry: dict = {"step": name}
        try:
            entry |= {"ok": True, "detail": action()}
        except (WorkerFailure, UserFacingError, snapshot.SnapshotError, OSError, ValueError) as error:
            entry |= {"ok": False, "detail": {"error": str(error)}}
        entry["seconds"] = round(time.monotonic() - started, 2)
        report["steps"].append(entry)
        on_step(entry)
        if not entry["ok"]:
            raise UpgradeFailed(name, entry["detail"]["error"], report)

    def select() -> dict:
        envs.require(target)
        return {"package": f"openminion=={target}", "environment": envs.env_dir(target).name}

    def migrate() -> dict:
        worker = Worker(target, home, world, arm, log=log, key_env=key_env)
        try:
            opened = worker.open()
            worker.close()
        finally:
            worker.kill()
        return {"versions": opened["versions"]}

    def storage_verify() -> dict:
        # Without --sqlite the command checks an empty in-memory database instead of the home (docs/findings.md, T-07).
        result = envs.run_cli(target, home, "storage", "verify", "--sqlite", str(home / MAIN_DB), "--json")
        if result.returncode != 0:
            raise ValueError(f"storage verify exited with {result.returncode}: {result.stderr.strip()[-400:]}")
        return {"command": f"openminion storage verify --sqlite {MAIN_DB.as_posix()} --json",
                "exit_code": result.returncode,
                "modules": len(json.loads(result.stdout[result.stdout.index("{"):])["modules"])}

    def integrity() -> dict:
        # `storage verify` reads only the file it is given, so the other databases are checked here.
        report["schema_after"] = snapshot.describe_home(home)
        if broken := [k for k, v in report["schema_after"].items() if v["integrity"] != "ok"]:
            raise ValueError(f"integrity check failed for {', '.join(broken)}")
        return {"databases": len(report["schema_after"]), "integrity": "ok"}

    step("writers_closed", lambda: {"databases": snapshot.assert_no_writer(home)})
    step("select_package", select)
    step("migrate_on_first_open", migrate)
    step("storage_verify", storage_verify)
    step("integrity_check", integrity)
    before, after = report["schema_before"], report["schema_after"]
    report["migrated"] = sorted(k for k in after if k not in before or before[k]["schema"] != after[k]["schema"]
                                or before[k]["definition_sha256"] != after[k]["definition_sha256"])
    return report
