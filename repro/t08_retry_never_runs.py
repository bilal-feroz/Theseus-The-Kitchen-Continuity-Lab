"""T-08: after a tool failed once, the same call in the same turn is answered without running the tool again."""

import json

from harness import Model, new_home, open_runtime, report
from openminion import Agent, tool

ran = []


class StationUnavailable(Exception):
    pass


@tool(min_scope="READ_ONLY", idempotent=True)
def check_stove(order_id: str) -> str:
    """Check the stove for one order."""
    ran.append(order_id)
    if len(ran) == 1:
        raise StationUnavailable("The stove is restarting. Try again now.")
    return "{}"


model = Model()
runtime = open_runtime(new_home("home", model))
call = ("check_stove", {"order_id": "A-1"})
with Agent(runtime=runtime, instructions="You run a kitchen.", tools=[check_stove], session_id="s") as agent:
    model.replies = [call, call, "Done."]
    first = agent.run("Check the stove for A-1.")
    in_one_turn, asked, sent = len(ran), model.calls, model.sent()
    model.replies = [call, "Done."]
    agent.run("Check the stove for A-1 again.")
runtime.close()
answers = [m["content"] for m in model.requests[2]["messages"] if m["role"] == "tool"]
report("T-08", asked == 2 and in_one_turn == 1, model_asked=asked, tool_ran_in_that_turn=in_one_turn,
       tool_ran_in_the_next_turn=len(ran) - in_one_turn, exception_text_reached_the_model="restarting" in sent,
       exception_class_reached_the_model="StationUnavailable" in sent,
       answer_to_the_second_call=json.dumps(answers[-1:])[:700])
