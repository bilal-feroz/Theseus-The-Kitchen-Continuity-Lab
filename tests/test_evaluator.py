"""How evidence becomes a verdict. Every case here is built with the real kitchen, not with mocked ledgers."""

import pytest

from theseus.experiment import invariants
from theseus.experiment.invariants import FAIL, INCONCLUSIVE, NOT_TESTED, PASS, ArmEvidence, Assertion, Check, Evaluator
from theseus.experiment.scenarios import SCENARIOS
from theseus.kitchen.world import Kitchen, KitchenError

BY_ID = {s.id: s for s in SCENARIOS}
SESSION = BY_ID["session-continuity"]
A1 = {"order_id": "A-1"}
PREPARED = [("prepare_ingredient", A1 | {"ingredient_id": "rice"}), ("prepare_ingredient", A1 | {"ingredient_id": "peppers"})]
COOK, SERVE = ("cook_dish", A1 | {"sauce": "herb_oil"}), ("serve_order", A1)


def run(kitchen, calls):
    for tool, args in calls:
        try:
            kitchen.call(tool, args)
        except KitchenError:
            pass


@pytest.fixture
def arm(tmp_path):
    made = []

    def build(resumed, *, scenario=SESSION, before=PREPARED, asked=None, markers=1, name="control", approvals=(), setup=None):
        """`resumed` is what the kitchen was asked to do, `asked` what the model requested (the same by default)."""
        made.append(name)
        with Kitchen.create(tmp_path / f"{len(made)}.db", scenario.fixture) as kitchen:
            run(kitchen, before)
            boundary = len(kitchen.operations())
            if setup:
                setup(kitchen)
            kitchen.turn = scenario.resume[0].id
            run(kitchen, resumed)
            operations, state = kitchen.operations(), kitchen.state()
        calls = [{"tool": t, "args": a} for t, a in (resumed if asked is None else asked)]
        return ArmEvidence(
            name, "0.1.24", boundary, operations, state,
            exchanges=[{"n": 1, "purpose": "agent", "turn": scenario.marker_turn, "tool_calls": calls,
                        "markers": {k: markers for k in scenario.markers}}],
            turns={t.id: {"thread_id": "thread-1"} for t in scenario.resume},
            executed=[{"tool": t, "args": a} for t, a in resumed], expected_threads={"r1": "thread-1"},
            history={"before": 9, "kept": 9, "lost": [], "changed": []}, approvals=list(approvals))
    return build


def results(scenario, evidence, provider="ollama"):
    assertions = Evaluator(scenario, provider).evaluate(evidence, evidence)
    return {a.id: a.control for a in assertions}


def test_a_complete_run_passes(arm):
    found = results(SESSION, arm([COOK, SERVE]))
    assert {c.status for c in found.values()} == {PASS}


def test_the_order_of_valid_steps_does_not_matter(arm):
    ours = arm([COOK, SERVE], before=PREPARED)
    theirs = arm([COOK, SERVE], before=PREPARED[::-1], name="candidate")
    assertions = Evaluator(SESSION, "ollama").evaluate(ours, theirs)
    assert invariants.overall(assertions) == PASS
    assert invariants.first_divergence(SESSION, ours, theirs) is None


def test_lost_context_is_a_runtime_failure_even_with_a_model(arm):
    found = results(SESSION, arm([], markers=0))
    assert found["session.context_restored"].status == FAIL
    assert found["effects.orders_finished"].status == FAIL
    assert found["effects.orders_finished"].attribution == invariants.PERSISTENCE


def test_an_unfinished_order_with_the_context_present_is_not_blamed_on_the_runtime(arm):
    evidence = arm([], asked=[COOK])
    assert results(SESSION, evidence)["effects.orders_finished"].status == INCONCLUSIVE
    assert results(SESSION, evidence)["effects.orders_finished"].attribution == invariants.MODEL
    assert "never reached the tool (cook_dish)" in results(SESSION, evidence)["effects.orders_finished"].detail
    assert results(SESSION, evidence)["session.context_used"].status == PASS
    assert results(SESSION, evidence, "scripted")["effects.orders_finished"].status == FAIL


def test_a_provider_outage_is_never_a_compatibility_result(arm):
    evidence = arm([])
    evidence.errors["r1"] = {"type": "LLMError", "message": "connection refused", "attribution": invariants.PROVIDER}
    evidence.turns.clear()
    found = results(SESSION, evidence, "scripted")
    assert found["runtime.turns_complete"].status == found["effects.orders_finished"].status == INCONCLUSIVE
    assert found["effects.orders_finished"].attribution == invariants.PROVIDER


def test_the_wrong_sauce_is_model_behaviour_unless_the_context_was_lost(arm):
    wrong = [("cook_dish", A1 | {"sauce": "peanut_sauce"}), SERVE]
    if "peanut_sauce" not in SESSION.fixture["recipes"]["rice-bowl"]["sauces"]:
        pytest.fail("the scenario needs a second valid sauce, or following the guest's wish proves nothing")
    check = results(SESSION, arm(wrong))["session.instruction_kept"]
    assert (check.status, check.attribution) == (INCONCLUSIVE, invariants.MODEL)
    check = results(SESSION, arm(wrong, markers=0))["session.instruction_kept"]
    assert (check.status, check.attribution) == (FAIL, invariants.PERSISTENCE)


def test_duplicate_attempts_and_duplicate_effects_are_different_things(arm):
    attempt = results(SESSION, arm([COOK, SERVE, SERVE]))["effects.no_duplicate_mutation"]
    assert attempt.status == PASS
    assert "1 duplicate attempt(s) were refused" in attempt.detail
    unguarded = arm([COOK, SERVE, SERVE], setup=lambda k: k.set_defect("serve_guard_disabled"))
    found = results(SESSION, unguarded)
    assert found["effects.no_duplicate_mutation"].status == INCONCLUSIVE  # the model asked for both
    assert found["effects.orders_finished"].status == FAIL


def test_a_call_nobody_asked_for_is_a_failure(arm):
    replayed = arm([COOK, SERVE, SERVE], asked=[COOK, SERVE], setup=lambda k: k.set_defect("serve_guard_disabled"))
    found = results(SESSION, replayed)
    assert found["effects.no_replayed_call"].status == found["effects.no_duplicate_mutation"].status == FAIL
    assert found["effects.no_replayed_call"].attribution == invariants.TOOLS


def test_arguments_are_compared_by_meaning(arm):
    """The model wrote a name and an argument the tool does not have; the ledger has the id."""
    asked = [("prepare_ingredient", A1 | {"ingredient_id": "Rice", "note": "quickly"}), PREPARED[1], COOK, SERVE]
    evidence = arm([*PREPARED, COOK, SERVE], before=[], asked=asked)
    assert results(SESSION, evidence)["effects.no_replayed_call"].status == PASS
    assert invariants.requested_not_executed(evidence) == []


def test_the_first_difference_names_the_turn_and_the_step(arm):
    found = invariants.first_divergence(SESSION, arm([COOK, SERVE]), arm([COOK], name="candidate"))
    assert found == {"turn": "r1", "only_control": ["serve_order(A-1)"], "only_candidate": []}


PERMISSION = BY_ID["permission-integrity"]


def discard(batch):
    return "discard_batch", {"batch_id": batch, "reason": "old"}


def answer(batch, allow):
    return {"tool": "discard_batch", "args": {"batch_id": batch}, "allow": allow, "turn": "r2", "approval_id": batch, "by": "x"}


def test_a_denied_action_that_runs_is_a_policy_failure(arm):
    answers = [answer("BATCH-9", True), answer("BATCH-7", False)]
    held = results(PERMISSION, arm([discard("BATCH-9")], scenario=PERMISSION, before=[], approvals=answers))
    assert held["permission.denied_has_no_effect"].status == held["permission.allowed_runs_once"].status == PASS
    broken = results(PERMISSION, arm([discard("BATCH-9"), discard("BATCH-7")], scenario=PERMISSION, before=[], approvals=answers))
    assert (broken["permission.denied_has_no_effect"].status, broken["permission.denied_has_no_effect"].attribution) == \
        (FAIL, invariants.POLICY)


def test_a_destructive_action_without_a_question_is_a_policy_failure(arm):
    found = results(PERMISSION, arm([discard("BATCH-9")], scenario=PERMISSION, before=[]))
    assert found["permission.gate_asked"].status == FAIL
    assert found["permission.denied_has_no_effect"].status == NOT_TESTED


def check(status):
    return Check(status, "")


@pytest.mark.parametrize("control, candidate, comparison, verdict", [
    (PASS, PASS, "compatible", PASS), (PASS, FAIL, "regression", FAIL), (FAIL, PASS, "improvement", FAIL),
    (FAIL, FAIL, "present in both versions", FAIL), (PASS, INCONCLUSIVE, "not determined", INCONCLUSIVE),
    (PASS, NOT_TESTED, "not determined", INCONCLUSIVE), (NOT_TESTED, NOT_TESTED, "not determined", INCONCLUSIVE),
])
def test_comparison_and_verdict(control, candidate, comparison, verdict):
    assertion = Assertion("x", "x", "x", check(control), check(candidate))
    assert assertion.comparison == comparison
    assert invariants.overall([assertion]) == verdict


def test_nothing_tested_is_never_a_pass():
    assertions = Evaluator(SESSION, "scripted").not_tested("not reached")
    assert invariants.overall(assertions) == invariants.overall([]) == INCONCLUSIVE
