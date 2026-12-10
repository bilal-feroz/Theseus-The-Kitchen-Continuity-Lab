"""T-07: `openminion storage verify` does not look at the databases of the home it is given.

Without --sqlite it checks the path ":memory:". On Windows that cannot be opened, so a healthy home fails. Elsewhere it is an
empty database, so a damaged home passes.
"""

import platform

from harness import Model, cli, new_home, open_runtime, report
from openminion import Agent

model = Model()
home = new_home("home", model)
runtime = open_runtime(home)
with Agent(runtime=runtime, instructions="You are helpful.", session_id="s") as agent:
    agent.run("Hello")
runtime.close()
data = home / ".openminion"
main = data / "state" / "openminion.db"
plain = cli(home, "storage", "verify").returncode
single = cli(home, "storage", "verify", "--sqlite", str(main)).returncode
broken = [path for path in sorted(data.rglob("*.db")) if path != main]
for path in broken:
    path.write_bytes(b"this is not a database " * 400)
single_damaged = cli(home, "storage", "verify", "--sqlite", str(main)).returncode
main.write_bytes(b"this is not a database " * 400)
plain_damaged = cli(home, "storage", "verify").returncode
report("T-07", plain == plain_damaged and single == single_damaged == 0, system=platform.system(),
       exit_codes={"healthy home": plain, "every database overwritten with text": plain_damaged},
       exit_codes_with_sqlite={"healthy home": single, "every other database overwritten with text": single_damaged},
       databases_overwritten=len(broken) + 1)
