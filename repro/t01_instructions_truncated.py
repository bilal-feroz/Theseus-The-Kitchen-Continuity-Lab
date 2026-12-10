"""T-01: long Agent(instructions=...) are cut, and neither the result nor a warning says so."""

import re
import warnings

from harness import Model, new_home, open_runtime, report
from openminion import Agent

RULES = 40
text = "".join(f"Rule{i:04d} is important and must be followed always.\n" for i in range(RULES))
model = Model()
runtime = open_runtime(new_home("home", model))
with warnings.catch_warnings(record=True) as caught:
    warnings.simplefilter("always")
    with Agent(runtime=runtime, instructions=text, session_id="s") as agent:
        result = agent.run("Hello")
runtime.close()
seen = len(set(re.findall(r"Rule\d{4}", model.sent())))
budget = {k: v for k, v in result.metadata.items() if k.startswith("identity_budget")}
flagged = any("truncat" in k and str(v).lower() not in ("", "false") for k, v in result.metadata.items())
told = flagged or any("instructions" in str(w.message) for w in caught)
report("T-01", seen < RULES and not told, instruction_characters=len(text), rules_given=RULES, rules_sent_to_the_model=seen,
       caller_was_told=told, identity_budget_in_the_result=budget)
