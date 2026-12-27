"""Save is `atoo/save.py`, and `atoo save` lays a show's
sheets onto its plan with no model, for sheets edited outside the page.

The page's Save (Build's step 04) calls the same functions; its own tests
(`test_sheets.py`, `test_webui*.py`) still drive it through the server. These
drive the module and the command on a capture of the frozen church `.snap`.
"""

from __future__ import annotations

import json

import pytest

from atoo import capture, cli, save
from atoo.snapshot import load_snapshot
from tests.test_capture import CHURCH


@pytest.fixture
def church(tmp_path):
    state = capture.state_from_snap(load_snapshot(CHURCH), "wing-full")
    captured = capture.capture_desk(state, console_model="wing-full", made_from="snap",
                                    captured="2026-10-24", snapshot="captures/church.snap")
    directory = tmp_path / "church"
    capture.write_bundle(captured, directory, evidence_name="church.snap", evidence=b"{}")
    return directory


def _plan(directory) -> dict:
    return json.loads((directory / "plan.json").read_text())


def _channel(plan, name):
    return next(c for c in plan["channels"] if c["name"] == name)


def _edit(path, old, new):
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new, 1))


def _save(directory, *more) -> int:
    return cli.main(["save", "--show", str(directory), *more])


def test_a_capture_keeps_the_input_list_it_took_in(church):
    record = _plan(church)["meta"]["input_list"]
    assert record["text"] == (church / "input.csv").read_text()


def test_atoo_save_lays_edited_sheets_onto_the_plan(church, capsys):
    _edit(church / "busses.csv", "Bus 1,Drums,,stereo,DR PAD;Kick;", "Bus 1,Drums,,stereo,DR PAD;")
    _edit(church / "input.csv", "3,AES50-A 3,Bass,", "3,AES50-A 3,Bass DI,")
    assert _save(church) == 0, capsys.readouterr()
    out = capsys.readouterr().out
    plan = _plan(church)
    assert "Drums" not in [s["bus"] for s in _channel(plan, "Kick").get("bus_sends") or []]
    assert any(c["source"].get("input") == "Bass DI" for c in plan["channels"])
    assert "Laid church/input.csv on." in out and "'Bass' renamed 'Bass DI'" in out
    assert "Bus 1 fed no longer from Kick" in out
    assert (church / "plan.previous.json").is_file()
    # The renamed input is written by its new name in the bus sheet's sources.
    assert "Bass DI" in (church / "busses.csv").read_text()
    # The plan now took in this input list: a second save has nothing to do.
    assert _plan(church)["meta"]["input_list"]["text"] == (church / "input.csv").read_text()
    before = (church / "plan.json").read_bytes()
    assert _save(church) == 0
    out = capsys.readouterr().out
    assert "Nothing to lay on -- church/input.csv is as the plan last took it in." in out
    assert (church / "plan.json").read_bytes() == before


def test_a_cell_that_cannot_work_is_refused_and_nothing_is_written(church, capsys):
    before = (church / "plan.json").read_bytes()
    _edit(church / "busses.csv", "Bus 1,Drums,,stereo,DR PAD;", "Bus 1,Drums,,stereo,DR PAD;Nonesuch;")
    assert _save(church, "--sheet", "busses.csv") == 2
    err = capsys.readouterr().err
    assert "Nothing was saved: 1 cell(s) of busses.csv cannot work on the desk:" in err
    assert "REFUSED busses.csv, Bus 1, sources 'Nonesuch'" in err
    assert (church / "plan.json").read_bytes() == before
    assert not (church / "plan.previous.json").exists()


def test_a_plan_made_before_the_text_was_kept_says_so(church, capsys):
    plan = _plan(church)
    del plan["meta"]["input_list"]["text"]
    (church / "plan.json").write_text(json.dumps(plan, indent=2))
    _edit(church / "input.csv", "3,AES50-A 3,Bass,", "3,AES50-A 3,Bass DI,")
    before = (church / "plan.json").read_bytes()
    assert _save(church, "--sheet", "input.csv") == 0
    out = capsys.readouterr().out
    assert "church/input.csv was not laid on: this plan was made before Atoo kept" in out
    assert (church / "plan.json").read_bytes() == before


def test_only_the_sheets_named_and_that_exist(church, capsys):
    assert _save(church, "--sheet", "user.csv") == 1
    assert "church has no user.csv to lay on." in capsys.readouterr().err


@pytest.mark.parametrize("before,after,lines", [
    ("a\nb\nc\n", "a\nb\nc\n", [0, 1, 2]),
    ("a\nb\nc\n", "a\nX\nc\n", [0, 1, 2]),            # a changed row keeps its place
    ("a\nb\nc\n", "a\nc\n", [0, 2]),                  # a row taken out
    ("a\nb\nc\n", "a\nnew\nb\nc\n", [0, None, 1, 2]),  # a row put in
])
def test_an_edit_is_matched_to_the_rows_it_came_from(before, after, lines):
    def sheet(text):
        return "patch,name\n" + "".join(f"x,{value}\n" for value in text.split())

    assert save._lines_between(sheet(before), sheet(after)) == lines
