"""T-09: the memory block has room for about two short facts. The rest is cut, and the result does not say so."""

from harness import Model, new_home, open_runtime, report
from openminion import Agent

ALLERGIES = {"Mara": "peanuts", "Jon": "milk", "Ines": "eggs", "Emil": "soy", "Noor": "wheat", "Tomas": "celery",
             "Lena": "mustard", "Omar": "sesame"}
model = Model()
runtime = open_runtime(new_home("home", model))
for guest, food in ALLERGIES.items():
    fact = f"guest {guest} is allergic to {food}."
    model.replies = [("memory.write", {"record_type": "fact", "key": f"guest_{guest.lower()}_allergy", "title": f"Guest {guest}",
                                       "content": fact}), "Noted."]
    with Agent(runtime=runtime, instructions="You run a kitchen.", tools=["memory.write"], session_id=f"note-{guest}") as agent:
        agent.run(f"Remember: {fact}")
model.requests.clear()
with Agent(runtime=runtime, instructions="You run a kitchen.", session_id="service") as agent:
    result = agent.run("List every guest who is allergic to something.")
runtime.close()
text = model.requests[0]["messages"][0]["content"]
block = text.split("[GATEWAY MEMORY CONTEXT]")[-1].split("[TASK HEADER]")[0]
shown = [guest for guest, food in ALLERGIES.items() if food in block]
report("T-09", len(shown) < len(ALLERGIES) and "[truncated]" in block, facts_stored=len(ALLERGIES), facts_sent_to_the_model=shown,
       block_characters=len(block), metadata_memory_envelope_truncated=result.metadata.get("memory_envelope_truncated"))
