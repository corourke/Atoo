"""What "the desk already holds it" means for a dB value and for a name.

A write is skipped when the desk already holds the plan's value, and the
readback after a write is a MATCH when it reads the same. Both use
`apply._values_equal`. Its 2% relative fallback was unit-blind: 2% of -40 dB
is 0.8 dB, so a threshold of -40 against a desk holding -40.75 was "already
set", skipped, and the stated value never reached the desk. And a name that
read as a number was compared as one: "007" and "7" were the same strip name.

On a simulated desk with the packaged Demo applied, a dB value moved by less
than 2% but more than a quarter dB is written back, and a strip renamed to a
number the desk holds in another spelling is written. The addresses are taken
from the Demo's own writes, never named here, and nothing reads `examples/`.
"""

from __future__ import annotations

import pytest

from atoo.apply import _values_equal
from tests.snap_desk import PairedSnapDesk
from tests.test_apply_stereo_pair_gain import demo_plan, fresh_desk, full_apply, written


@pytest.mark.parametrize("plan, desk, address", [
    (-40.0, -40.75, "/ch/1/dyn/thr"),
    (-60.0, -61.1, "/ch/1/fdr"),
    (-20.0, -20.3, "/ch/1/send/1/lvl"),
    (80.0, 81.5, "/ch/1/gate/range"),
    (100.0, 101.9, "/ch/1/dyn/mix"),
])
def test_a_db_value_off_by_more_than_a_quarter_db_is_not_the_same(plan, desk, address):
    assert not _values_equal("f", plan, desk, address)


@pytest.mark.parametrize("plan, desk, address", [
    (-40.0, -40.1, "/ch/1/dyn/thr"),
    (-144.0, -144, "/ch/1/fdr"),
    (0.0, 0.0, "/bus/1/lvl"),
])
def test_a_db_value_within_a_quarter_db_is_the_same(plan, desk, address):
    assert _values_equal("f", plan, desk, address)


@pytest.mark.parametrize("plan, desk", [("007", "7"), ("1", "1.0"), (" 5", "5"), ("1e1", "10")])
def test_a_name_is_text_even_when_it_reads_as_a_number(plan, desk):
    assert not _values_equal("s", plan, desk, "/ch/1/name")
    assert not _values_equal("s", plan, desk, "/ch/1/tags")


def test_a_list_choice_spelled_as_a_number_is_still_one_choice():
    assert _values_equal("s", "5", "5.0", "/ch/1/dyn/ratio")


def _applied():
    desk = fresh_desk(PairedSnapDesk)
    result = full_apply(demo_plan(), desk, dry_run=False)
    assert not result.mismatches
    return desk, result


def test_a_threshold_the_desk_holds_three_quarters_of_a_db_off_is_written():
    desk, first = _applied()
    address, value = next((w.address, w.intended_value) for w in first.writes
                          if w.address.endswith("/dyn/thr") and isinstance(w.intended_value, float)
                          and w.intended_value <= -10)
    desk.values[address] = value - 0.75          # inside 2%, outside a quarter dB
    result = full_apply(demo_plan(), desk, dry_run=False)
    assert address in written(result)
    assert desk.values[address] == pytest.approx(value)
    assert not result.mismatches


def test_a_strip_named_007_is_written_over_a_desk_holding_7():
    desk, _ = _applied()
    plan = demo_plan()
    plan["channels"][0]["name"] = "007"
    first = full_apply(plan, desk, dry_run=False)
    address = next(w.address for w in first.writes
                   if w.address.endswith("/name") and w.intended_value == "007")
    desk.values[address] = "7"
    result = full_apply(plan, desk, dry_run=False)
    assert address in written(result) and desk.values[address] == "007"
