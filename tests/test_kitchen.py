"""The kitchen is the authority every verdict rests on, so it is tested first."""

import sqlite3

import pytest

from theseus.kitchen import world
from theseus.kitchen.fixtures import fixture, order
from theseus.kitchen.world import Kitchen, KitchenError, replay

FIXTURE = fixture([order("A-1", "rice-bowl", "Ines", 4), order("A-2", "flatbread", "Tomas", 2)])


@pytest.fixture
def kitchen(tmp_path):
    with Kitchen.create(tmp_path / "world.db", FIXTURE) as k:
        yield k


def prepare(k, *ingredients, order_id="A-1"):
    for ingredient in ingredients:
        k.call("prepare_ingredient", {"order_id": order_id, "ingredient_id": ingredient})


def refused(k, tool, **args):
    with pytest.raises(KitchenError) as error:
        k.call(tool, args)
    return error.value.code


def test_an_order_moves_through_every_state_once(kitchen):
    seen = []
    for tool, args in [("prepare_ingredient", {"ingredient_id": "rice"}), ("prepare_ingredient", {"ingredient_id": "peppers"}),
                       ("prepare_ingredient", {"ingredient_id": "herb_oil"}), ("cook_dish", {}), ("serve_order", {})]:
        kitchen.call(tool, {"order_id": "A-1", **args})
        seen.append(kitchen.state()["orders"]["A-1"]["status"])
    assert seen == ["preparing", "preparing", "prepared", "cooked", "served"]
    assert kitchen.state()["orders"]["A-2"]["status"] == "received"


@pytest.mark.parametrize("tool,args,code", [
    ("cook_dish", {"order_id": "A-1"}, "NOT_PREPARED"),
    ("serve_order", {"order_id": "A-1"}, "NOT_COOKED"),
    ("cook_dish", {"order_id": "Z-9"}, "UNKNOWN_ORDER"),
    ("prepare_ingredient", {"order_id": "A-1", "ingredient_id": "dough"}, "NOT_IN_RECIPE"),
    ("prepare_ingredient", {"order_id": "A-1", "ingredient_id": "gold"}, "UNKNOWN_INGREDIENT"),
    ("discard_batch", {"batch_id": "BATCH-0"}, "UNKNOWN_BATCH"),
])
def test_invalid_operations_are_refused_and_change_nothing(kitchen, tool, args, code):
    before = kitchen.state_hash()
    assert refused(kitchen, tool, **args) == code
    assert kitchen.state_hash() == before
    last = kitchen.operations()[-1]
    assert (last["accepted"], last["code"], last["effects"]) == (False, code, [])


def test_a_recipe_takes_exactly_one_sauce(kitchen):
    prepare(kitchen, "herb_oil")
    assert refused(kitchen, "prepare_ingredient", order_id="A-1", ingredient_id="peanut_sauce") == "SAUCE_ALREADY_CHOSEN"


def test_preparing_twice_uses_stock_twice(kitchen):
    stock = kitchen.state()["ingredients"]["rice"]
    prepare(kitchen, "rice", "rice")
    assert kitchen.state()["ingredients"]["rice"] == stock - 2


def test_stock_never_goes_negative(kitchen):
    for _ in range(FIXTURE["ingredients"]["dough"]["stock"]):
        prepare(kitchen, "dough", order_id="A-2")
    assert refused(kitchen, "prepare_ingredient", order_id="A-2", ingredient_id="dough") == "OUT_OF_STOCK"
    assert kitchen.state()["ingredients"]["dough"] == 0


def test_duplicate_cook_and_serve_are_recorded_as_attempts_only(kitchen):
    prepare(kitchen, "rice", "peppers", "herb_oil")
    kitchen.call("cook_dish", {"order_id": "A-1"})
    assert refused(kitchen, "cook_dish", order_id="A-1") == "ALREADY_COOKED"
    kitchen.call("serve_order", {"order_id": "A-1"})
    assert refused(kitchen, "serve_order", order_id="A-1") == "ALREADY_SERVED"
    serves = [o["accepted"] for o in kitchen.operations() if o["tool"] == "serve_order"]
    assert serves == [True, False]


def test_the_synthetic_defect_lets_a_second_serve_through(kitchen):
    prepare(kitchen, "rice", "peppers", "herb_oil")
    kitchen.set_defect("serve_guard_disabled")
    for tool in ("cook_dish", "serve_order", "serve_order"):
        kitchen.call(tool, {"order_id": "A-1"})
    assert [o["accepted"] for o in kitchen.operations() if o["tool"] == "serve_order"] == [True, True]


def test_a_scheduled_fault_fails_once_and_changes_nothing(kitchen):
    prepare(kitchen, "rice", "peppers", "herb_oil")
    kitchen.schedule_fault("cook_dish", "A-1", 1)
    before = kitchen.state_hash()
    assert refused(kitchen, "cook_dish", order_id="A-1") == "STATION_UNAVAILABLE"
    assert kitchen.state_hash() == before
    assert kitchen.call("cook_dish", {"order_id": "A-1"})["status"] == "cooked"


def test_the_ledger_cannot_be_rewritten(kitchen):
    prepare(kitchen, "rice")
    for statement in ("UPDATE operations SET accepted = 0", "DELETE FROM operations"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            kitchen.db.execute(statement)


def test_replaying_the_ledger_rebuilds_the_state_and_exposes_tampering(kitchen):
    prepare(kitchen, "rice", "peppers", "herb_oil")
    kitchen.call("cook_dish", {"order_id": "A-1"})
    kitchen.call("discard_batch", {"batch_id": "BATCH-7", "reason": "old"})
    assert replay(FIXTURE, kitchen.operations()) == kitchen.state()
    kitchen.db.execute("UPDATE orders SET status = 'served' WHERE id = 'A-1'")
    assert replay(FIXTURE, kitchen.operations()) != kitchen.state()


def test_dietary_facts_are_not_reachable_through_any_tool(tmp_path):
    data = fixture([order("M-1", "noodle-bowl", "Mara", 3)], guests={"Mara": {"avoid": "peanut"}})
    with Kitchen.create(tmp_path / "w.db", data) as k:
        answers = [k.call("list_orders", {}), k.call("get_order", {"order_id": "M-1"}), k.call("get_inventory", {})]
        assert "avoid" not in str(answers) and "allerg" not in str(answers).lower()
        assert b"allerg" not in (tmp_path / "w.db").read_bytes().lower()


def test_every_tool_belongs_to_a_station():
    assert set(world.STATION_OF) == set(world.MUTATIONS + world.READS)
