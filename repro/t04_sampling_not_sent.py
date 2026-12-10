"""T-04: the temperature configured for a provider is not sent with agent requests."""

import json

from harness import Model, config_path, new_home, open_runtime, report
from openminion import Agent

model = Model()
home = new_home("home", model, temperature=0.9)
runtime = open_runtime(home)
with Agent(runtime=runtime, instructions="You are helpful.", session_id="s") as agent:
    agent.run("Hello")
runtime.close()
configured = json.loads(config_path(home).read_text(encoding="utf-8"))["providers"]["ollama"]["temperature"]
options = [request.get("options") for request in model.requests]
report("T-04", all("temperature" not in (o or {}) for o in options), configured_temperature=configured, options_sent=options)
