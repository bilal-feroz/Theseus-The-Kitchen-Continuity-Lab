"""T-03: on a resumed thread a valid tool call is dropped if it lacks `task_update`, which the tool schema calls optional."""

from harness import Model, new_home, open_runtime, report
from openminion import Agent, tool

ran = []


@tool(min_scope="READ_ONLY", idempotent=True)
def get_order(order_id: str) -> str:
    """Show one order."""
    ran.append(order_id)
    return "{}"


def second_turn(name: str, update: dict) -> tuple[list[str], str, dict]:
    model = Model()
    runtime = open_runtime(new_home(name, model))
    with Agent(runtime=runtime, instructions="You manage orders.", tools=[get_order], session_id="s") as agent:
        model.replies = [("get_order", {"order_id": "A-1"}), "Seen."]
        first = agent.run("Look at order A-1.")
        ran.clear()
        model.requests.clear()
        model.replies = [("get_order", {"order_id": "A-2", **update}), "Seen."]
        result = agent.run("Now look at order A-2.", thread_id=first.thread_id)
    runtime.close()
    return list(ran), result.text, model.requests[0]["tools"][0]["function"]["parameters"]


without, reply, schema = second_turn("without", {})
message = "Now look at order A-2."
with_update, *_ = second_turn("with", {"task_update": {"operation": "update", "expected_revision": 1, "user_quote": message,
                                                       "objective": message}})
required = "task_update" in schema.get("required", [])
report("T-03", without == [] and with_update == ["A-2"] and not required, schema_marks_it_required=required,
       ran_without_task_update=without, ran_with_task_update=with_update, reply_without=reply)
