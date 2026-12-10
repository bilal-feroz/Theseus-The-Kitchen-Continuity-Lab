"""T-07: `openminion storage verify` does not look at the databases of the home it is given."""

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
plain = cli(home, "storage", "verify")
healthy = cli(home, "storage", "verify", "--sqlite", str(main))
broken = [path for path in sorted(data.rglob("*.db")) if path != main]
for path in broken:
    path.write_bytes(b"this is not a database " * 400)
damaged = cli(home, "storage", "verify", "--sqlite", str(main))
report("T-07", plain.returncode != 0 and healthy.returncode == damaged.returncode == 0,
       exit_without_sqlite_on_a_healthy_home=plain.returncode, exit_with_sqlite_on_a_healthy_home=healthy.returncode,
       databases_overwritten_with_text=[p.relative_to(data).as_posix() for p in broken],
       exit_with_sqlite_after_that=damaged.returncode, message_without_sqlite=(plain.stdout + plain.stderr).strip()[-300:])
