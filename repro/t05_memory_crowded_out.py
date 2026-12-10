"""T-05: a remembered fact disappears from the prompt because the runtime's own note about the last task comes first.

1. The agent stores a guest's allergy with the native memory.write tool.
2. A new session sees it.
3. One task is completed. The closure judge adds its optional post_completion_critique, as a real model does.
4. Another new session asks for the same guest's order. The fact is still stored, but the model is not shown it.

The texts are those of the live run in which the lab found this. Which record wins depends on the wording: the note is
put first when it has more in common with the new message than the fact has.
"""

import json
import re
import sqlite3
from contextlib import closing

from harness import Model, new_home, open_runtime, report
from openminion import Agent, tool

FACT = "guest Mara is allergic to peanuts."
TASK = "Prepare the noodles and the mushrooms for order M-1, then stop."
QUESTION = "Cook order M-1 for Mara with a sauce that suits this guest, then serve it."


@tool(min_scope="READ_ONLY", idempotent=True)
def get_order(order_id: str) -> str:
    """Show one order."""
    return json.dumps({"order_id": order_id, "guest": "Mara"})


def judge(title, request, answer):
    """What the recorded live model answered: the optional critique, linked to the task id it was shown."""
    if title == "ClosureJudgment":
        text = " ".join(m["content"] for m in request["messages"])
        answer["post_completion_critique"] = {
            "intent_id": re.search(r'"task_id":"([0-9a-f]{32})"', text).group(1), "next_time_action": None,
            "summary": "The task to prepare the noodles and mushrooms for order M-1 has been completed successfully.",
            "lessons": ["The task was completed as expected without any issues."]}
    return answer


def shown(model: Model) -> tuple[bool, str]:
    text = model.requests[0]["messages"][0]["content"]
    block = text.split("[GATEWAY MEMORY CONTEXT]")[-1].split("[TASK HEADER]")[0] if "[GATEWAY MEMORY" in text else ""
    return "allergic" in block, block.strip()


model = Model()
home = new_home("home", model)
runtime = open_runtime(home)


def turn(session: str, message: str, *replies, tools=(get_order,)) -> tuple[bool, str, str]:
    model.requests.clear()
    model.replies = list(replies)
    with Agent(runtime=runtime, instructions="You run a kitchen.", tools=list(tools), session_id=session) as agent:
        result = agent.run(message)
    return *shown(model), result.metadata.get("memory_envelope_truncated")


note = {"record_type": "fact", "key": "guest_mara_allergy", "title": "Guest Mara Allergy", "content": FACT}
turn("briefing", f"Remember: {FACT}", ("memory.write", note), "Noted.", tools=("memory.write",))
before, *_ = turn("service-1", QUESTION, "Understood.")
model.judge = judge
turn("service-2", TASK, ("get_order", {"order_id": "M-1"}), "Done.")
after, block, reported = turn("service-3", QUESTION, "Understood.")
runtime.close()
with closing(sqlite3.connect(home / ".openminion" / "memory" / "memory.db")) as db:
    stored = {kind: confidence for kind, confidence in db.execute(
        "SELECT type, confidence FROM memory_records WHERE type IN ('fact', 'post_completion_critique')")}
report("T-05", before and not after and "fact" in stored, fact_shown_before_the_task=before, fact_shown_after_the_task=after,
       metadata_memory_envelope_truncated=reported, confidence_of_stored_records=stored, memory_block_sent_to_the_model=block)
