"""A bus-sheet Save on a captured show whose desk has two
channels of one name.

A desk with two "Acoustic" strips is ordinary, and a captured plan keeps
both names as the desk has them; the input list, and the bus sheet Capture
writes, tell them apart by their input names ("Acoustic" and
"Acoustic (CH 2)"). The sheet's overlay keyed channels by name, so taking
one of them off a bus changed nothing and said nothing, and taking both off
left the first still sending while saying it no longer did.

Channels are now the strip they are on, and a sheet spells a repeated name
by the channel's input name.
"""

from __future__ import annotations

import csv
import io

import pytest

from atoo import capture, sheets
from atoo.audit import ConsoleState


@pytest.fixture(scope="module")
def captured():
    state = ConsoleState({
        "/dca/1/name": "Drums", "/mgrp/1/name": "ALL", "/bus/1/name": "Wedges",
        "/ch/1/name": "Acoustic", "/ch/1/in/conn/grp": "A", "/ch/1/in/conn/in": 1,
        "/ch/2/name": "Acoustic", "/ch/2/in/conn/grp": "A", "/ch/2/in/conn/in": 2,
        "/ch/3/name": "Vox", "/ch/3/in/conn/grp": "A", "/ch/3/in/conn/in": 3,
        "/ch/1/send/1/on": 1, "/ch/2/send/1/on": 1, "/ch/3/send/1/on": 1,
    }, console_model="wing-compact")
    return capture.capture_desk(state, console_model="wing-compact", made_from="snap",
                                captured="2026-11-07")


def _rows(cap) -> list[dict]:
    return list(csv.DictReader(io.StringIO(cap.busses_csv())))


def _bus1(rows) -> dict:
    return next(r for r in rows if r["bus"] == "Bus 1")


def _sends_to_wedges(plan) -> dict[int, bool]:
    return {c["channel"]: any(s.get("bus") == "Wedges" for s in c.get("bus_sends") or [])
            for c in plan["channels"]}


def test_the_captured_sheet_tells_the_two_apart_and_says_its_plan(captured):
    assert _bus1(_rows(captured))["sources"] == "Acoustic;Acoustic (CH 2);Vox"
    result = sheets.overlay_busses(captured.plan, _rows(captured), before=_rows(captured))
    assert result.refusals == [] and result.changes == []
    assert result.plan == captured.plan


def test_the_plan_read_back_spells_a_repeated_name_by_its_input(captured):
    [row] = [r for r in sheets.bus_rows_from_plan(captured.plan) if r["bus"] == "Bus 1"]
    assert row["sources"] == "Acoustic;Acoustic (CH 2);Vox"


def test_taking_the_second_off_takes_that_strip_off(captured):
    rows = _rows(captured)
    _bus1(rows)["sources"] = "Acoustic;Vox"
    result = sheets.overlay_busses(captured.plan, rows, before=_rows(captured))
    assert result.refusals == []
    assert _sends_to_wedges(result.plan) == {1: True, 2: False, 3: True}
    assert result.changes == ["Bus 1 fed no longer from Acoustic (CH 2)"]


def test_taking_the_first_off_takes_that_strip_off(captured):
    rows = _rows(captured)
    _bus1(rows)["sources"] = "Acoustic (CH 2);Vox"
    result = sheets.overlay_busses(captured.plan, rows, before=_rows(captured))
    assert _sends_to_wedges(result.plan) == {1: False, 2: True, 3: True}
    assert result.changes == ["Bus 1 fed no longer from Acoustic"]


def test_taking_both_off_takes_both_off(captured):
    rows = _rows(captured)
    _bus1(rows)["sources"] = "Vox"
    result = sheets.overlay_busses(captured.plan, rows, before=_rows(captured))
    assert _sends_to_wedges(result.plan) == {1: False, 2: False, 3: True}
    assert result.changes == ["Bus 1 fed no longer from Acoustic, Acoustic (CH 2)"]


def test_a_name_typed_for_both_means_both_and_says_so(captured):
    """A cell written by hand with the desk's name for both strips: both are
    read, and that is said."""
    rows = _rows(captured)
    _bus1(rows)["sources"] = "Vox"
    off = sheets.overlay_busses(captured.plan, rows, before=_rows(captured)).plan
    rows = [dict(r) for r in sheets.bus_rows_from_plan(off)]
    _bus1(rows)["sources"] = "Vox;CH 2"
    result = sheets.overlay_busses(off, rows)
    assert _sends_to_wedges(result.plan) == {1: False, 2: True, 3: True}
    plan = {**captured.plan, "channels": [{**c, "source": {**c["source"], "input": "Guitar"}}
                                          for c in captured.plan["channels"]]}
    rows = [dict(r) for r in sheets.bus_rows_from_plan(plan)]
    _bus1(rows)["sources"] = "Acoustic"
    result = sheets.overlay_busses(plan, rows)
    assert _sends_to_wedges(result.plan) == {1: True, 2: True, 3: False}
    assert any("'Acoustic' names 2 channels (CH 1, CH 2)" in n for n in result.notes)


def test_a_new_matrix_takes_the_strip_its_cell_names(captured):
    rows = _rows(captured)
    rows.append({**{k: "" for k in rows[0]}, "bus": "Matrix 1", "name": "Record",
                 "sources": "Acoustic (CH 2)"})
    result = sheets.overlay_busses(captured.plan, rows, before=_rows(captured))
    assert result.refusals == []
    sends = {c["channel"]: [s["matrix"] for s in c.get("matrix_sends") or []]
             for c in result.plan["channels"]}
    assert sends == {1: [], 2: ["Record"], 3: []}
    [row] = [r for r in sheets.bus_rows_from_plan(result.plan) if r["bus"] == "Matrix 1"]
    assert row["sources"] == "Acoustic (CH 2)"
