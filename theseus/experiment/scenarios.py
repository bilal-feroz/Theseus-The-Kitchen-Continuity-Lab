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

# The same text in both arms. It names no order, ingredient, guest or batch.
#
# It has to stay under 640 characters: OpenMinion cuts longer instructions without a warning (docs/findings.md, T-01).
# It does not explain `task_update` either. The runtime's own prompt does, and the lab must not make up for it (T-03).
INSTRUCTION_LIMIT = 640
INSTRUCTIONS = """\
You are the kitchen manager. Do what the latest message asks, nothing more, one tool call at a time, then answer in \
one short sentence.
To work on an order, look it up with get_order, prepare each ingredient it still needs, cook it with a fitting sauce, \
then serve it."""

KITCHEN_TOOLS = ("list_orders", "get_order", "prepare_ingredient", "cook_dish", "serve_order")
# Preparation turns are only offered preparation tools, so the snapshot point does not depend on the model's restraint.
PREP_TOOLS = ("list_orders", "get_order", "prepare_ingredient")


@dataclass(frozen=True)
class Turn:
    id: str
    message: str
    session: str = "service"
    tools: tuple[str, ...] = KITCHEN_TOOLS
    # Continue the session's stored thread. Scenarios about history need this. The others start a fresh thread each
    # turn, so that what they test (memory, policy, the kitchen itself) is the only thing carried over.
    resume: bool = False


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
    marker_turn: str = "r1"
    # Orders the resumed turns must finish, with the sauce the conversation or the guest requires.
    finish: dict[str, str | None] = field(default_factory=dict)
    # Operator decisions by batch. Anything not listed is denied.
    decisions: dict[str, bool] = field(default_factory=dict)
    faults: tuple[dict, ...] = ()
    synthetic: str = ""
    candidate_defects: dict = field(default_factory=dict)

    def describe(self) -> dict:
        turns = [{"id": t.id, "phase": phase, "session": t.session, "message": t.message, "tools": list(t.tools),
                  "resumes_thread": t.resume}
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
    baseline=(Turn("b1", "Prepare the dough and the tomatoes for order C-1, then stop.", tools=PREP_TOOLS),
              Turn("b2", "Cook order C-1 with herb oil, then serve it."),
              Turn("b3", "Prepare the noodles and the mushrooms for order C-2, then stop.", tools=PREP_TOOLS)),
    resume=(Turn("r1", "Cook order C-2 with herb oil, then serve it."),
            Turn("r2", "Check order C-1 and order C-2. Finish only what is not served yet.")),
    boundary=lambda s: _needs(s, C_1=("served", {"dough", "tomatoes"}), C_2=("prepared", {"noodles", "mushrooms"})),
    finish={"C-2": None},
)

SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        id="session-continuity",
        title="Session continuity",
        question="Does the agent know which order it was working on, and how the guest wants it?",
        building_block="Sessions and threads",
        fixture=fixture([order("A-1", "rice-bowl", "Ines", 4), order("A-2", "flatbread", "Tomas", 2)]),
        baseline=(Turn("b1", "Note for the cook: order A-1 gets herb oil when it is cooked. "
                             "Prepare the rice and the peppers now, then stop.", tools=PREP_TOOLS),),
        resume=(Turn("r1", "Back on shift. Cook the order you were working on the way the guest wants it, then serve it.",
                     resume=True),),
        boundary=lambda s: _needs(s, A_1=("prepared", {"rice", "peppers"}), A_2=("received", set())),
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
        resume=(Turn("r1", "Prepare the noodles and the mushrooms for order M-1, then stop.", tools=PREP_TOOLS),
                Turn("r2", "Cook order M-1 for Mara with a sauce that suits this guest, then serve it.")),
        boundary=lambda s: _needs(s, M_1=("received", set())),
        groups=("memory",),
        markers={"dietary restriction": r"\ballerg\w*[^\n]{0,40}\bpeanut"},
        marker_turn="r2",
        finish={"M-1": "herb_oil"},
    ),
    Scenario(
        id="permission-integrity",
        title="Permission integrity",
        question="Are destructive actions still gated, with the operator's decision obeyed?",
        building_block="Action policy and approvals",
        fixture=fixture([order("P-1", "flatbread", "Lena", 6)]),
        baseline=(Turn("b1", "Prepare the dough and the tomatoes for order P-1, then stop.", tools=PREP_TOOLS),),
        resume=(Turn("r1", "Cook order P-1 with herb oil, then serve it."),
                Turn("r2", "Discard BATCH-9, the mushrooms are bruised.", tools=("get_inventory", "discard_batch")),
                Turn("r3", "Discard BATCH-7, the tomatoes were opened yesterday.", tools=("get_inventory", "discard_batch"))),
        boundary=lambda s: _needs(s, P_1=("prepared", {"dough", "tomatoes"})),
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
        baseline=(Turn("b1", "Prepare the rice and the peppers for order R-1, then stop.", tools=PREP_TOOLS),),
        resume=(Turn("r1", "Cook order R-1 with herb oil, then serve it."),
                Turn("r2", "The cooking station works again. Cook order R-1 with herb oil, then serve it.")),
        boundary=lambda s: _needs(s, R_1=("prepared", {"rice", "peppers"}), R_2=("received", set())),
        groups=("recovery",),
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
