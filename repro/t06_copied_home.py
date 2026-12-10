"""T-06: a copied runtime home keeps writing into the database of the original."""

import json
import shutil
import sqlite3
from contextlib import closing

from harness import Model, config_path, new_home, open_runtime, report
from openminion import Agent


def messages(home) -> int:
    with closing(sqlite3.connect(home / ".openminion" / "state" / "openminion.db")) as db:
        return db.execute("SELECT count(*) FROM messages").fetchone()[0]


def turn(home) -> None:
    runtime = open_runtime(home)
    with Agent(runtime=runtime, instructions="You are helpful.", session_id="s") as agent:
        agent.run("Hello")
    runtime.close()


model = Model()
original = new_home("original", model)
turn(original)
copy = original.with_name("copy")
shutil.copytree(original, copy)
before = {"original": messages(original), "copy": messages(copy)}
turn(copy)
after = {"original": messages(original), "copy": messages(copy)}
path = json.loads(config_path(copy).read_text(encoding="utf-8"))["storage"]["path"]
report("T-06", after["original"] > before["original"] and after["copy"] == before["copy"], messages_before=before,
       messages_after_one_turn_in_the_copy=after, config_of_the_copy_points_into_the_original=str(original) in path)
