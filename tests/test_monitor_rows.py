"""What the desk's monitor outputs listen to, as two rows of `outputs.csv`:
`Monitor 1,Matrix 4` (the phones) and `Monitor 2,Main 1` (the monitor speakers).

Capture writes them; a Save and a build lay them on the plan's `monitors`; Apply sets each
monitor the plan names; a monitor with no row is left alone; `Monitor 3`, or a source no monitor
can take, is refused naming the cell. The desk is the frozen church snapshot
(`tests/fixtures/church-full-2026-10-24.snap`: monitor 1 listens to Matrix 4 "Main PFl", monitor
2 to Main 1 "Main"). Nothing under `examples/` is read.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from atoo import apply, bundle, capture, outputs_sheet, verify_plan
from atoo.snapshot import load_snapshot

from conftest import require_fastapi_testclient  # noqa: E402

CHURCH = Path(__file__).parent / "fixtures" / "church-full-2026-10-24.snap"


@pytest.fixture(scope="module")
def church() -> capture.Capture:
    state = capture.state_from_snap(load_snapshot(CHURCH), "wing-full")
    return capture.capture_desk(state, console_model="wing-full", made_from="snap",
                                captured="2026-10-24", snapshot="captures/church.snap")


def _rows(church, **sources) -> list[dict]:
    """The captured sheet's rows, each monitor's source as `sources` says (`Monitor_1="Bus 12"`;
    None drops the row)."""
    out = []
    for row in outputs_sheet.read_rows(church.outputs_csv()):
        key = row["output"].replace(" ", "_")
        if key in sources:
            if sources[key] is None:
                continue
            row = dict(row, source=sources[key])
        out.append(row)
    return out


def _save(church, rows):
    return outputs_sheet.overlay(church.plan, rows, complete=True, console_model="wing-full")


def _monitor_writes(plan: dict) -> dict:
    targets, _warnings = apply._build_write_targets(plan, True)
    return {t.address: t.compute_value(None) for t in targets if t.address.startswith("/cfg/mon/")}


# -- capture ----------------------------------------------------------------------------------

def test_a_capture_writes_a_row_for_each_monitor(church):
    text = church.outputs_csv()
    assert text.endswith("Monitor 1,Matrix 4,\nMonitor 2,Main 1,\n")
    assert church.plan["monitors"] == {"1": "MTX.4", "2": "MAIN.1"}


def test_the_sheet_laid_back_on_its_own_plan_changes_nothing(church):
    result = _save(church, outputs_sheet.read_rows(church.outputs_csv()))
    assert (result.changes, result.refusals) == ([], [])
    assert result.plan["monitors"] == church.plan["monitors"]


# -- a Save -----------------------------------------------------------------------------------

def test_a_save_sets_a_monitor_to_any_main_matrix_bus_or_aux(church):
    result = _save(church, _rows(church, Monitor_1="Bus 12", Monitor_2="aux 3"))
    assert result.refusals == []
    assert result.plan["monitors"] == {"1": "BUS.12", "2": "AUX.3"}
    assert result.changes == [
        "Monitor 1 (the phones) listens to Bus 12 (was Matrix 4)",
        "Monitor 2 (the monitor speakers) listens to Aux 3 (was Main 1)"]
    assert _monitor_writes(result.plan) == {"/cfg/mon/1/src": "BUS.12", "/cfg/mon/2/src": "AUX.3"}


def test_off_is_the_desks_word_and_is_written(church):
    result = _save(church, _rows(church, Monitor_2="off"))
    assert result.plan["monitors"] == {"1": "MTX.4", "2": "OFF"}
    assert _monitor_writes(result.plan)["/cfg/mon/2/src"] == "OFF"


@pytest.mark.parametrize("source", [None, ""])
def test_a_removed_or_blank_row_leaves_the_monitor_alone(church, source):
    """The plan stops saying, so Apply writes nothing there: the desk's monitor 2 stays as it
    is."""
    result = _save(church, _rows(church, Monitor_2=source))
    assert result.refusals == []
    assert result.plan["monitors"] == {"1": "MTX.4"}
    assert result.changes == ["Monitor 2 (the monitor speakers): no row, so Apply leaves it as "
                              "the desk has it (was Main 1)"]
    assert _monitor_writes(result.plan) == {"/cfg/mon/1/src": "MTX.4"}


def test_a_side_is_read_as_the_whole_object_and_said(church):
    result = _save(church, _rows(church, Monitor_2="Main 1 L"))
    assert (result.changes, result.refusals) == ([], [])
    assert result.notes == ["outputs.csv, Monitor 2: Main 1 L read as Main 1: a monitor listens "
                            "to the whole Main, both sides"]


@pytest.mark.parametrize("extra, refused", [
    ({"output": "Monitor 3", "source": "Main 1"},
     "outputs.csv, Monitor 3, output 'Monitor 3': the desk has two monitor outputs: Monitor 1 "
     "(the phones) and Monitor 2 (the monitor speakers)"),
    ({"output": "Monitor 1", "source": "Matrix 9"},
     "outputs.csv, Monitor 1, source 'Matrix 9': the desk has Matrix 1-8, so there is no "
     "Matrix 9"),
    ({"output": "Monitor 1", "source": "LCL 3"},
     "outputs.csv, Monitor 1, source 'LCL 3': 'LCL 3' is not a source a monitor can listen to: "
     "write a Main, Matrix, Bus or Aux and its number (Matrix 4, Main 1, Bus 12, Aux 3), or OFF"),
])
def test_what_no_monitor_can_be_is_refused_naming_the_cell(church, extra, refused):
    rows = _rows(church, Monitor_1=None) + [dict(extra, notes="")]
    result = _save(church, rows)
    assert [r.text() for r in result.refusals] == [refused]


def test_two_rows_for_one_monitor_are_refused(church):
    rows = _rows(church) + [{"output": "monitor 1", "source": "Bus 2", "notes": ""}]
    assert [r.text() for r in _save(church, rows).refusals] == [
        "outputs.csv, Monitor 1, output 'monitor 1': is listed twice (lines 149 and 151): a "
        "monitor listens to one source"]


# -- a build ----------------------------------------------------------------------------------

def _built(church) -> dict:
    """The captured plan as a build might make it: the conventions said nothing about the
    monitors."""
    plan = copy.deepcopy(church.plan)
    plan.pop("monitors")
    return plan


def test_a_build_lays_the_rows_on_and_says_so(church, tmp_path):
    from atoo.cli import _lay_on_outputs_sheet

    (tmp_path / bundle.OUTPUTS).write_text(church.outputs_csv())

    class Show:
        directory = tmp_path

    plan = _built(church)
    findings = _lay_on_outputs_sheet(plan, Show, "wing-full")
    assert plan["monitors"] == {"1": "MTX.4", "2": "MAIN.1"}
    assert [f.message for f in findings] == [
        "outputs.csv wins over the conventions: Monitor 1 (the phones) listens to Matrix 4.",
        "outputs.csv wins over the conventions: Monitor 2 (the monitor speakers) listens to "
        "Main 1."]
    # ... so the phones Matrix is said at INFO again, not warned.
    found = verify_plan.verify_plan(plan, console_model="wing-full").findings
    assert ("note", "output.monitor-source") in [
        (f.severity.value, f.code) for f in found if f.where == "outputs[Main PFl]"]


def test_a_build_leaves_a_monitor_with_no_row_to_the_plan(church):
    plan = copy.deepcopy(church.plan)
    plan["monitors"] = {"1": "MTX.4", "2": "BUS.3"}
    result = outputs_sheet.overlay(plan, _rows(church, Monitor_2=None), complete=False,
                                   console_model="wing-full")
    assert result.plan["monitors"] == {"1": "MTX.4", "2": "BUS.3"} and result.changes == []


def test_the_build_precheck_refuses_monitor_3(tmp_path):
    from atoo.cli import _precheck_show

    class Show:
        directory = tmp_path

    (tmp_path / bundle.OUTPUTS).write_text(
        "output,source,notes\nMonitor 1,Matrix 4,\nMonitor 3,Main 1,\nMonitor 2,Main 9,\n")
    assert _precheck_show([], Show, "wing-full") == [
        "outputs.csv, Monitor 3, output 'Monitor 3': the desk has two monitor outputs: Monitor 1 "
        "(the phones) and Monitor 2 (the monitor speakers)",
        "outputs.csv, Monitor 2, source 'Main 9': the desk has Main 1-4, so there is no Main 9"]


# -- verify, and the reply ----------------------------------------------------------------------

def test_a_bus_a_monitor_listens_to_needs_no_output(church):
    plan = copy.deepcopy(church.plan)
    bus_name, bus = next((k, b) for k, b in plan["busses"].items() if b.get("index") == 9)
    bus["destination"], bus["destinations"] = None, []
    bus.pop("bus_sends", None), bus.pop("matrix_sends", None)
    plan["monitors"]["1"] = "BUS.9"
    found = [(f.severity.value, f.code, f.message)
             for f in verify_plan.verify_plan(plan, console_model="wing-full").findings
             if f.where == f"busses[{bus_name}]"]
    assert ("note", "output.monitor-source",
            f"Bus 9 '{bus_name}' is the source of the desk's monitor 1 (the phones), so it needs "
            "no output") in found
    assert not [f for f in found if f[1] == "bus.no-destination"]


def test_two_outputs_claiming_one_monitor_keep_the_first_and_warn():
    from atoo.reply_expand import expand_monitor_sources

    plan = {"outputs": {"Phones": {"kind": "matrix", "index": 4, "monitor_source": [1]},
                        "IEM": {"kind": "matrix", "index": 5, "monitor_source": [1]}}}
    findings: list = []
    assert expand_monitor_sources(plan, findings) == 1
    assert plan["monitors"] == {"1": "MTX.4"}
    assert not any("monitor_source" in o for o in plan["outputs"].values())
    assert [(f.severity.value, f.message) for f in findings] == [
        ("warning", "monitor 1 (the phones) listens to Matrix 4 'Phones'; 'IEM' also said it was "
                    "its source, and was not made so")]


# -- a Keep, or a bus-sheet Save, brings the rows along ---------------------------------------

def test_the_sheet_follows_a_plan_whose_monitors_changed(church):
    after = copy.deepcopy(church.plan)
    after["monitors"] = {"1": "BUS.12"}
    text, said = outputs_sheet.follow_plan(church.outputs_csv(), church.plan, after,
                                           complete=True)
    assert text.endswith("Monitor 1,Bus 12,\n") and "Monitor 2," not in text
    assert said == ["Monitor 1 from Bus 12", "Monitor 2 removed"]
    # A show with no sheet is not given one for its monitors.
    assert outputs_sheet.follow_plan(None, church.plan, after, complete=False) == (None, [])


# -- the page ---------------------------------------------------------------------------------

fastapi_testclient = require_fastapi_testclient()


@pytest.fixture
def show(tmp_path, church):
    from atoo.webui import create_app

    directory = tmp_path / "church"
    capture.write_bundle(copy.deepcopy(church), directory, evidence_name="church.snap",
                         evidence=b"{}")
    app = create_app(initial_bundle=str(directory))
    with fastapi_testclient.TestClient(app) as c:
        c.directory = directory
        yield c


def test_the_table_shows_the_monitor_rows_and_a_save_keeps_their_notes(show):
    sheet = show.get("/api/build/outputs-sheet").json()["outputs_sheet"]
    assert sheet["rows"][-2:] == [{"output": "Monitor 1", "source": "Matrix 4", "notes": ""},
                                  {"output": "Monitor 2", "source": "Main 1", "notes": ""}]
    rows = [dict(r, source="matrix 5", notes="Pastor's phones") if r["output"] == "Monitor 1"
            else r for r in sheet["rows"]]
    r = show.post("/api/build/outputs-sheet/save", json={
        "expected_sha256": sheet["sha256"], "expected_bundle": str(show.directory), "rows": rows})
    assert r.status_code == 200, r.text
    assert "Monitor 1 (the phones) listens to Matrix 5 (was Matrix 4)" in r.json()["message"]
    text = (show.directory / bundle.OUTPUTS).read_text()
    assert text.endswith("Monitor 1,Matrix 5,Pastor's phones\nMonitor 2,Main 1,\n")
    plan = json.loads((show.directory / "plan.json").read_text())
    assert plan["monitors"] == {"1": "MTX.5", "2": "MAIN.1"}


def test_a_refused_monitor_row_is_named_in_the_check(show):
    rows = show.get("/api/build/outputs-sheet").json()["outputs_sheet"]["rows"]
    rows = rows + [{"output": "Monitor 3", "source": "Main 1", "notes": ""}]
    body = show.post("/api/build/outputs-sheet/check", json={"rows": rows}).json()
    assert [(r["row"], r["column"]) for r in body["refusals"]] == [("Monitor 3", "output")]


def test_the_page_reads_a_monitor_row_as_one(show):
    """The Python suite cannot see the browser code: the table must not read `Monitor 1` as a
    socket of a group called MONITOR (it would fold the two rows into a run), and must label
    its refusals as the server names them."""
    js = show.get("/static/setup.js").text
    for wanted in ("function outMonitor(text)", "function outMonitorSource(text)",
                   "return `Monitor ${monitor}`;", "!/^monitor$/i.test(m[1])",
                   "const src = outRowSource(row);", "Monitor 1 (the phones) and Monitor 2"):
        assert wanted in js, wanted


def test_build_04_draws_the_monitor_rows_and_names_a_refused_one(tmp_path, church):
    """In Chromium: the two monitor rows are rows of their own (not folded into a run of a
    group called MONITOR), each with its object's name; the heading counts them apart from the
    sockets; and a source the desk lacks is named in red under its row."""
    from test_webui_choosers import _chromium, _serve
    from atoo.webui import create_app

    chromium = _chromium()
    from playwright.sync_api import sync_playwright

    directory = tmp_path / "church"
    capture.write_bundle(copy.deepcopy(church), directory, evidence_name="church.snap",
                         evidence=b"{}")
    plan_path = directory / "plan.json"
    server, thread, url = _serve(create_app(
        initial_plan=json.loads(plan_path.read_text()), initial_plan_path=str(plan_path),
        initial_bundle=str(directory)))
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=chromium)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900},
                                        color_scheme="dark")
                page.add_init_script(
                    "try { localStorage.setItem('atoo.demoPopupSeen', '1'); } catch (e) {}")
                page.goto(url)
                page.click("#tab-plan")
                page.wait_for_selector("#plan-sockets-table", timeout=30000)
                assert "147 SOCKETS · 2 MONITORS" in page.locator(
                    "#plan-render .block-head").all_inner_texts()[-2].upper()
                rows = page.locator("#plan-sockets-table tr[data-out-label^='Monitor']")
                assert rows.count() == 2
                assert [[i.input_value() for i in rows.nth(n).locator("input").all()[:2]]
                        for n in range(2)] == [["Monitor 1", "Matrix 4"], ["Monitor 2", "Main 1"]]
                assert rows.nth(0).locator(".out-objname").inner_text() == "Main PFl"
                rows.nth(0).locator("input[data-out-col='source']").fill("Matrix 9")
                page.wait_for_selector("#plan-sockets-table tr.row-refusal", timeout=10000)
                assert page.locator("#plan-sockets-table tr.row-refusal").all_inner_texts() == [
                    '\tsource "Matrix 9": the desk has Matrix 1-8, so there is no Matrix 9']
            finally:
                browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)
