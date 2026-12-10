"""A resumed agent must have to remember. These tests keep the answers out of what it is told."""

import re

import pytest

from theseus.experiment.scenarios import INSTRUCTION_LIMIT, INSTRUCTIONS, SCENARIOS
from theseus.kitchen.fixtures import INGREDIENTS
from theseus.provider.tap import Tap  # noqa: F401  (imported so a broken tap fails here, not in a long run)

BY_ID = {s.id: s for s in SCENARIOS}


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.id)
def test_no_resume_message_contains_a_fact_the_runtime_has_to_remember(scenario):
    texts = [t.message for t in scenario.resume] + [INSTRUCTIONS]
    for name, pattern in scenario.markers.items():
        assert any(re.search(pattern, t.message, re.IGNORECASE) for t in scenario.baseline), f"{name} is never said"
        assert not [t for t in texts if re.search(pattern, t, re.IGNORECASE)], f"{name} is given away"


def test_the_instructions_name_nothing_from_the_kitchen():
    assert len(INSTRUCTIONS) < INSTRUCTION_LIMIT
    assert not re.search(r"\b[A-Z]-\d|BATCH", INSTRUCTIONS)
    assert not [i for i in INGREDIENTS if i.replace("_", " ") in INSTRUCTIONS.lower()]


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.id)
def test_every_scenario_is_consistent(scenario):
    turns = [*scenario.baseline, *scenario.resume]
    assert len({t.id for t in turns}) == len(turns)
    assert scenario.marker_turn in {t.id for t in scenario.resume}
    assert set(scenario.finish) <= {o["id"] for o in scenario.fixture["orders"]}
    assert set(scenario.decisions) <= set(scenario.fixture["batches"])
    assert "discard_batch" not in {tool for t in scenario.baseline for tool in t.tools}


def test_only_the_labelled_scenario_contains_a_defect():
    for scenario in SCENARIOS:
        assert bool(scenario.candidate_defects) == bool(scenario.synthetic) == scenario.id.startswith("synthetic")


def test_the_permission_scenario_covers_both_answers():
    assert set(BY_ID["permission-integrity"].decisions.values()) == {True, False}
