"""T-02: a second run with the same session_id does not see the first one. Passing thread_id brings the history back."""

from harness import Model, new_home, open_runtime, report
from openminion import Agent

model = Model()
runtime = open_runtime(new_home("home", model))
with Agent(runtime=runtime, instructions="You are helpful.", session_id="user-1") as agent:
    first = agent.run("My order is number CANARY-42.")
    model.requests.clear()
    second = agent.run("What is my order number?")
    by_session = "CANARY-42" in model.sent()
    model.requests.clear()
    agent.run("What is my order number?", thread_id=first.thread_id)
    by_thread = "CANARY-42" in model.sent()
runtime.close()
report("T-02", not by_session and by_thread, history_sent_with_session_id_only=by_session, history_sent_with_thread_id=by_thread,
       both_runs_used_one_thread=first.thread_id == second.thread_id)
