"""T-10: `openminion storage verify` reports a failed check as passed.

`run_storage_verify` reads `report.passed`, which `VerificationReport` does not have, and falls back to True. A database
whose `PRAGMA quick_check` is not ok is reported as passed with exit code 0. Only an exception from SQLite counts as a fail.
"""

import json
import sqlite3
from contextlib import closing

from harness import WORK, cli, report
from openminion.modules.storage.migrations.verify import run_verification

home = WORK / "home"
home.mkdir()
database = WORK / "session.db"
# A NULL stored before the schema declares the column NOT NULL: SQLite opens the file, and quick_check reports the row.
with closing(sqlite3.connect(database)) as conn:
    conn.execute("CREATE TABLE t(a)")
    conn.execute("INSERT INTO t VALUES (NULL)")
    conn.execute("PRAGMA writable_schema=ON")
    conn.execute("UPDATE sqlite_master SET sql='CREATE TABLE t(a NOT NULL)' WHERE name='t'")
    conn.commit()
with closing(sqlite3.connect(database)) as conn:
    quick_check = conn.execute("PRAGMA quick_check").fetchone()[0]

checked = run_verification(module_id="session", db_path=database, level="quick")
done = cli(home, "storage", "verify", "--sqlite", str(database), "--module", "session", "--json")
status = json.loads(done.stdout)["modules"][0]["status"]
report("T-10", not checked.ok and status == "passed" and done.returncode == 0,
       quick_check=quick_check, run_verification_ok=checked.ok,
       findings=[finding.code for finding in checked.findings],
       report_has_passed=hasattr(checked, "passed"), cli_status=status, cli_exit_code=done.returncode)
