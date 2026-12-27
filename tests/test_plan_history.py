"""A way back for every writer of plan.json.

Every writer of a show's plan.json keeps the plan it replaces as
plan.previous.json, one generation, and says what it changed against it,
strip by strip; Back out (step 04, `atoo back-out`) puts it back, one step,
and leaves the sheets alone, saying which now differ. The plans are the
suite's frozen ones and the church desk's frozen capture, built in the test;
nothing reads `examples/`.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from atoo import cli, patch, plan_history, promote
from test_amend import applied_plan

from conftest import require_fastapi_testclient  # noqa: E402

fastapi_testclient = require_fastapi_testclient()


def _renamed(plan: dict, old: str, new: str) -> dict:
    plan = copy.deepcopy(plan)
    for channel in plan["channels"]:
        if channel["name"] == old:
            channel["name"] = new
    return plan


# --- writing plan.json ------------------------------------------------------

def test_a_first_write_keeps_nothing_and_says_nothing(tmp_path):
    assert plan_history.write_plan(tmp_path / "plan.json", applied_plan(), by="this Save") == []
    assert not (tmp_path / "plan.previous.json").exists()


def test_a_write_keeps_the_plan_it_replaces_one_generation_and_says_what_changed(tmp_path):
    first, second = applied_plan(), _renamed(applied_plan(), "Kick", "Kick In")
    third = _renamed(second, "Snare", "Snare Top")
    path = tmp_path / "plan.json"
    plan_history.write_plan(path, first, by="this Save")
    lines = plan_history.write_plan(path, second, by="this Save of busses.csv")
    assert json.loads((tmp_path / "plan.previous.json").read_text()) == first
    assert lines[0].startswith("What this Save of busses.csv changed in plan.json -- 1 strip "
                               "against plan.previous.json")
    assert plan_history.strips_changed(lines)
    assert "Kick In" in plan_history.brief(lines)
    # One generation: the next write keeps only the plan it replaces.
    plan_history.write_plan(path, third, by="this Save")
    assert json.loads((tmp_path / "plan.previous.json").read_text()) == second


def test_a_plan_that_is_not_a_shows_plan_json_keeps_nothing(tmp_path):
    out = tmp_path / "expanded.json"
    out.write_text("{}")
    plan_history.write_plan(out, applied_plan(), by="this preset expansion")
    assert not (tmp_path / "plan.previous.json").exists()


def test_a_write_that_changes_no_strip_says_so(tmp_path):
    path = tmp_path / "plan.json"
    plan_history.write_plan(path, applied_plan(), by="x")
    lines = plan_history.write_plan(path, applied_plan(), by="this Save of outputs.csv")
    assert not plan_history.strips_changed(lines)


# --- Back out ---------------------------------------------------------------

def test_back_out_puts_the_previous_plan_back_one_step(tmp_path):
    path = tmp_path / "plan.json"
    plan_history.write_plan(path, applied_plan(), by="x")
    plan_history.write_plan(path, _renamed(applied_plan(), "Kick", "Kick In"), by="this Save")
    result = plan_history.back_out(tmp_path)
    assert result.restored
    assert json.loads(path.read_text()) == applied_plan()
    assert not (tmp_path / "plan.previous.json").exists()
    assert result.lines[0].startswith("Backed out: plan.json is the plan the last change replaced")
    assert result.changed[0].startswith("What backing out changed in plan.json -- 1 strip")
    assert "Backed out" in result.message() and "Kick" in result.message()
    # One step: a second Back out has nothing to restore.
    again = plan_history.back_out(tmp_path)
    assert not again.restored and again.lines[0].startswith("Nothing to back out")
    assert json.loads(path.read_text()) == applied_plan()


def test_back_out_refuses_a_previous_plan_that_does_not_load(tmp_path):
    (tmp_path / "plan.json").write_text(json.dumps(applied_plan()))
    (tmp_path / "plan.previous.json").write_text("{not json")
    result = plan_history.back_out(tmp_path)
    assert not result.restored and "does not load" in result.lines[0]
    assert json.loads((tmp_path / "plan.json").read_text()) == applied_plan()


def test_the_back_out_command_is_the_same(tmp_path, capsys):
    path = tmp_path / "plan.json"
    plan_history.write_plan(path, applied_plan(), by="x")
    plan_history.write_plan(path, _renamed(applied_plan(), "Kick", "Kick In"), by="this Save")
    assert cli.main(["back-out", "--show", str(tmp_path)]) == 0
    assert capsys.readouterr().out.startswith("Backed out: plan.json")
    assert cli.main(["back-out", "--show", str(tmp_path)]) == 1
    assert "Nothing to back out" in capsys.readouterr().err


# --- Keep this in the show -------------------------------------------------

def test_keeping_a_change_keeps_the_plan_it_replaces(tmp_path):
    from test_patch_promote import _changed, _sheeted

    before = applied_plan()
    change_set = patch.empty_change_set("drop MLD VOX")
    change_set["drop"]["channels"] = ["MLD VOX"]
    after = _changed(before, change_set, "drop MLD VOX")
    show = _sheeted(tmp_path, before)
    on_disk = json.loads((show / "plan.json").read_text())
    kept = promote.keeping(show, before, after, "change 1: drop MLD VOX")
    promote.write(show, kept)
    assert json.loads((show / "plan.previous.json").read_text()) == on_disk
    assert kept.plan_changes[0].startswith("What keeping change 1: drop MLD VOX changed in "
                                           "plan.json")
    assert "MLD VOX" in plan_history.brief(kept.plan_changes)


# --- a Save in step 04, then Back out, through the page's API ---------------

@pytest.fixture
def church(tmp_path):
    from atoo import capture
    from atoo.snapshot import load_snapshot
    from atoo.webui import create_app

    snap = Path(__file__).parent / "fixtures" / "church-full-2026-10-24.snap"
    state = capture.state_from_snap(load_snapshot(str(snap)), "wing-full")
    result = capture.capture_desk(state, console_model="wing-full", made_from="snap",
                                  captured="2026-10-24", snapshot="captures/church.snap")
    directory = tmp_path / "church"
    capture.write_bundle(copy.deepcopy(result), directory, evidence_name="church.snap",
                         evidence=b"{}")
    with fastapi_testclient.TestClient(create_app(initial_bundle=str(directory))) as c:
        c.directory = directory
        yield c


def _move_bus_9(c) -> dict:
    sheet = c.get("/api/build/outputs-sheet").json()["outputs_sheet"]
    rows = [dict(r, output={"LCL 1": "AUX 1", "LCL 2": "AUX 2"}.get(r["output"], r["output"]))
            for r in sheet["rows"]]
    r = c.post("/api/build/outputs-sheet/save", json={
        "expected_sha256": sheet["sha256"], "expected_bundle": str(c.directory), "rows": rows})
    assert r.status_code == 200, r.text
    return r.json()


def test_a_save_says_what_it_changed_and_back_out_puts_the_plan_back(church):
    before = (church.directory / "plan.json").read_text()
    assert church.get("/api/build/sources").json()["plan_previous"] is False
    message = _move_bus_9(church)["message"]
    assert "What this Save of outputs.csv changed in plan.json -- 1 strip" in message
    assert "Presentr" in message
    assert "Back out puts the plan from before this Save back (plan.previous.json)." in message
    assert (church.directory / "plan.previous.json").read_text() == before
    assert church.get("/api/build/sources").json()["plan_previous"] is True

    r = church.post("/api/build/plan/back-out", json={"expected_bundle": str(church.directory)})
    assert r.status_code == 200, r.text
    body = r.json()
    assert (church.directory / "plan.json").read_text() == before
    assert not (church.directory / "plan.previous.json").exists()
    # The sheets are as the Save left them, and now differ from the plan.
    assert "\nAUX 1,Bus 9 L," in (church.directory / "outputs.csv").read_text()
    assert "outputs.csv" in body["sheets_differ"]
    assert "The sheets were not changed: " in body["message"]
    reasons = church.get("/api/build/sources").json()["plan_freshness"]["reasons"]
    assert "outputs_sheet" in [r["slot"] for r in reasons]
    assert church.get("/api/build/sources").json()["plan_previous"] is False
    # One step.
    again = church.post("/api/build/plan/back-out",
                        json={"expected_bundle": str(church.directory)})
    assert again.status_code == 409 and "Nothing to back out" in again.json()["error"]


def test_the_page_draws_back_out_from_the_payload(church):
    js = church.get("/static/setup.js").text
    html = church.get("/").text
    assert 'id="plan-back-out-btn"' in html and 'id="plan-back-out-text"' in html
    assert 'fetch("/api/build/plan/back-out", {' in js
    assert "body: JSON.stringify({ expected_bundle: SP.bundle() ? SP.bundle().directory : null })," in js
    assert "sources && sources.plan_previous" in js
    assert '"Back out: yes"' in js


def test_in_chromium_back_out_asks_once_then_puts_the_plan_back(tmp_path, monkeypatch):
    from atoo import capture
    from atoo.snapshot import load_snapshot
    from test_webui_ui_followups import _Browser, _open_step, _serve, create_app

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    snap = Path(__file__).parent / "fixtures" / "church-full-2026-10-24.snap"
    state = capture.state_from_snap(load_snapshot(str(snap)), "wing-full")
    result = capture.capture_desk(state, console_model="wing-full", made_from="snap",
                                  captured="2026-10-24", snapshot="captures/church.snap")
    directory = tmp_path / "church"
    capture.write_bundle(copy.deepcopy(result), directory, evidence_name="church.snap",
                         evidence=b"{}")
    before = (directory / "plan.json").read_text()
    app = create_app(initial_bundle=str(directory),
                     initial_plan=json.loads(before), initial_plan_path=str(directory / "plan.json"))
    with fastapi_testclient.TestClient(app) as c:
        c.directory = directory
        _move_bus_9(c)
    url, server, thread = _serve(app)
    try:
        with _Browser() as b:
            page = b.page(url, 1440)
            _open_step(page, "plan")
            line = page.locator("#plan-back-out")
            line.wait_for(state="visible", timeout=20000)
            assert "plan.previous.json holds the plan the last Save" in line.inner_text()
            page.click("#plan-back-out-btn")
            assert page.text_content("#plan-back-out-btn") == "Back out: yes"
            assert "Press again to back out." in page.inner_text("#plan-back-out-text")
            assert (directory / "plan.previous.json").exists()  # nothing yet
            page.click("#plan-back-out-btn")
            page.wait_for_function(
                "() => document.getElementById('plan-back-out-text').textContent"
                ".startsWith('Backed out')", timeout=20000)
            said = page.inner_text("#plan-back-out-text")
            assert "outputs.csv" in said and "now differ" in said
            assert page.locator("#plan-back-out-btn").is_hidden()
    finally:
        server.should_exit = True
        thread.join(timeout=5)
    assert (directory / "plan.json").read_text() == before
