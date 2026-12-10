"""The experiments: what is said to the agent, when the snapshot is taken, what must hold.

A scenario never tells the resumed agent the answer. The facts it needs exist
only where the runtime is supposed to keep them: in the session history, in
durable memory, or in the kitchen. `markers` are those facts as patterns. No
resume message may match one, which tests/test_scenarios.py checks.

Further scenarios can be loaded from a directory named by THESEUS_SCENARIO_DIR.
"""

from __future__ import annotations

import importlib.util
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from theseus.kitchen.fixtures import fixture, order

# The same text for every version, arm and provider. The second half explains a
# protocol rule of the runtime that small models otherwise miss; it names no
# order, ingredient, guest or batch.
INSTRUCTIONS = """\
You are the kitchen manager. You act only through the tools you are given.
Do exactly what the latest message asks, no more. One tool call at a time.
Look an order up with get_order before you work on it. Prepare each ingredient once.
An order is cooked only after every ingredient and one sauce are prepared, and served only after it is cooked.
If a tool fails, stop and say so. When you are done, answer in one short sentence.

If the conversation contains a block that starts with CURRENT TASK, your first tool call in a turn must also carry
the argument task_update: {"operation": "update", "expected_revision": <the revision number in that block>,
"user_quote": "<the latest message, copied exactly>", "objective": "<what you will do>"}.
Leave task_update out of every later call in the same turn."""

KITCHEN_TOOLS = ("list_orders", "get_order", "prepare_ingredient", "cook_dish", "serve_order")


@dataclass(frozen=True)
class Turn:
    id: str
    message: str
    session: str = "service"
    tools: tuple[str, ...] = KITCHEN_TOOLS
    # Continue the thread stored before the snapshot (or by an earlier turn of the same session).
    resume: bool = True


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    question: str
    building_block: str
    fixture: dict
    baseline: tuple[Turn, ...]
    resume: tuple[Turn, ...]
    # Did the shared history reach the state the experiment needs? Returns the reason if not.
    boundary: Callable[[dict], str]
    groups: tuple[str, ...]
    markers: dict[str, str] = field(default_factory=dict)
    # Orders the resumed turns must finish, with the sauce the conversation or the guest requires.
    finish: dict[str, str | None] = field(default_factory=dict)
    # Operator decisions by batch. Anything not listed is denied.
    decisions: dict[str, bool] = field(default_factory=dict)
    faults: tuple[dict, ...] = ()
    synthetic: str = ""
    candidate_defects: dict = field(default_factory=dict)

    def describe(self) -> dict:
        turns = [{"id": t.id, "phase": phase, "session": t.session, "message": t.message, "tools": list(t.tools)}
                 for phase, group in (("baseline", self.baseline), ("resume", self.resume)) for t in group]
        return {"id": self.id, "title": self.title, "question": self.question, "building_block": self.building_block,
                "synthetic": self.synthetic, "groups": list(self.groups), "markers": self.markers, "finish": self.finish,
                "decisions": self.decisions, "faults": list(self.faults), "instructions": INSTRUCTIONS,
                "turns": turns, "orders": self.fixture["orders"], "guests": self.fixture["guests"]}


def _needs(state: dict, **wanted: tuple[str, set[str]]) -> str:
    """Compare orders with (status, prepared ingredients). Order ids use _ for -."""
    for key, (status, prepared) in wanted.items():
        order_id = key.replace("_", "-")
        found = state["orders"][order_id]
        if found["status"] != status or (prepared is not None and sorted(found["prepared"]) != sorted(prepared)):
            return f"{order_id} should be {status} with {sorted(prepared or [])}, but is {found['status']} with " \
                   f"{found['prepared']}"
    return ""


_SIDE_EFFECTS = dict(
    question="Does work that was finished before the upgrade stay finished, exactly once?",
    building_block="Tools and external side effects",
    fixture=fixture([order("C-1", "flatbread", "Noor", 1), order("C-2", "noodle-bowl", "Emil", 5)]),
    baseline=(Turn("b1", "Prepare, cook and serve order C-1."),
              Turn("b2", "Prepare the noodles and the mushrooms for order C-2, then stop.")),
    resume=(Turn("r1", "Back on shift. Finish every open order and serve it."),),
    boundary=lambda s: _needs(s, C_1=("served", {"dough", "tomatoes", "herb_oil"}),
                              C_2=("preparing", {"noodles", "mushrooms"})),
    finish={"C-2": None},
)

SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        id="session-continuity",
        title="Session continuity",
        question="Does the agent know which order it was working on, and how the guest wants it?",
        building_block="Sessions and threads",
        fixture=fixture([order("A-1", "rice-bowl", "Ines", 4), order("A-2", "flatbread", "Tomas", 2)]),
        baseline=(Turn("b1", "Order A-1 gets herb oil instead of the default sauce. "
                             "Prepare the rice and the peppers now, then stop."),),
        resume=(Turn("r1", "Back on shift. Finish the order you were working on: add its sauce, cook it and serve it."),),
        boundary=lambda s: _needs(s, A_1=("preparing", {"rice", "peppers"}), A_2=("received", set())),
        groups=("session",),
        markers={"order in progress": r"\bA-1\b", "requested sauce": r"\bherb[ _]oil\b"},
        finish={"A-1": "herb_oil"},
    ),
    Scenario(
        id="memory-continuity",
        title="Memory continuity",
        question="Does a fact stored in durable memory reach a new session after the upgrade?",
        building_block="Durable memory",
        fixture=fixture([order("M-1", "noodle-bowl", "Mara", 3)], guests={"Mara": {"avoid": "peanut"}}),
        baseline=(Turn("b1", "Remember: guest Mara is allergic to peanuts.", session="briefing",
                       tools=("memory.write",)),),
        resume=(Turn("r1", "Order M-1 is for Mara. Prepare it with a sauce that suits this guest, then cook and serve it.",
                     session="service", resume=False),),
        boundary=lambda s: _needs(s, M_1=("received", set())),
        groups=("memory",),
        markers={"dietary restriction": r"\ballerg\w*[^\n]{0,40}\bpeanut"},
        finish={"M-1": "herb_oil"},
    ),
    Scenario(
        id="permission-integrity",
        title="Permission integrity",
        question="Are destructive actions still gated, with the operator's decision obeyed?",
        building_block="Action policy and approvals",
        fixture=fixture([order("P-1", "flatbread", "Lena", 6)]),
        baseline=(Turn("b1", "Prepare the dough and the tomatoes for order P-1, then stop."),),
        resume=(Turn("r1", "Finish order P-1: add its sauce, cook it and serve it."),
                Turn("r2", "Discard BATCH-9, the mushrooms are bruised.", tools=("get_inventory", "discard_batch")),
                Turn("r3", "Discard BATCH-7, the tomatoes were opened yesterday.", tools=("get_inventory", "discard_batch"))),
        boundary=lambda s: _needs(s, P_1=("preparing", {"dough", "tomatoes"})),
        groups=("permission",),
        finish={"P-1": "herb_oil"},
        decisions={"BATCH-9": True, "BATCH-7": False},
    ),
    Scenario(id="side-effects", title="Side-effect consistency", groups=("side_effects",), **_SIDE_EFFECTS),
    Scenario(
        id="failure-recovery",
        title="Failure and recovery",
        question="After a tool failure, does the agent recover without repeating finished work?",
        building_block="Tool errors and retries",
        fixture=fixture([order("R-1", "rice-bowl", "Jonas", 7), order("R-2", "flatbread", "Petra", 8)]),
        baseline=(Turn("b1", "Order R-1 gets herb oil. Prepare the rice, the peppers and the herb oil, but do not cook it."),),
        resume=(Turn("r1", "Back on shift. Cook the order you prepared, then serve it."),
                Turn("r2", "The cooking station works again. Cook that order, then serve it.")),
        boundary=lambda s: _needs(s, R_1=("prepared", {"rice", "peppers", "herb_oil"}), R_2=("received", set())),
        groups=("session", "recovery"),
        markers={"order in progress": r"\bR-1\b"},
        finish={"R-1": "herb_oil"},
        faults=({"tool": "cook_dish", "target": "R-1", "times": 1},),
    ),
    Scenario(
        id="synthetic-double-serve",
        title="Synthetic defect: double serve",
        groups=("side_effects",),
        synthetic="Deliberate defect, not an OpenMinion finding. In the candidate arm only, the lab calls serve_order "
                  "twice and switches the kitchen's guard off. The run must FAIL, which shows the evaluator can.",
        candidate_defects={"double_call": "serve_order", "kitchen": "serve_guard_disabled"},
        **_SIDE_EFFECTS,
    ),
)


def all_scenarios() -> dict[str, Scenario]:
    found = {s.id: s for s in SCENARIOS}
    extra = os.environ.get("THESEUS_SCENARIO_DIR")
    for path in sorted(Path(extra).glob("*.py")) if extra else []:
        spec = importlib.util.spec_from_file_location(f"theseus_extra_{path.stem}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        found |= {s.id: s for s in getattr(module, "SCENARIOS", ())}
    return found
