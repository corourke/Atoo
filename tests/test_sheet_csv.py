"""One CSV reader for the page's Save and the engine.

The Build page used to cut input.csv into records by counting quotes, while
the engine read it with Python's `csv`. One bare `"` in a cell (`12" snare`)
made the page merge every following row into one, and a Save of that row
deleted them. Now both read through `sheet_csv`; a Save whose page did not
see every record refuses, and a cell `csv` cannot read is refused, naming
its line, before anything is written. Every show here is built in the test;
nothing reads `examples/`.
"""

from __future__ import annotations

import pytest

from atoo import input_list, sheet_csv, source_edit
from conftest import require_fastapi_testclient  # noqa: E402

fastapi_testclient = require_fastapi_testclient()

import test_webui as webui_tests  # noqa: E402
from atoo.webui import create_app  # noqa: E402

HEADER = "patch,name,category,type,model,phantom,notes\n"
# The verifier's case: four rows, a bare quote in the second.
BARE = (HEADER
        + "AES50-A 1,Kick,drums,Mic,,FALSE,\n"
        + 'AES50-A 2,Snare,drums,Mic,,FALSE,12" snare\n'
        + "AES50-A 3,Tom,drums,Mic,,FALSE,\n"
        + "AES50-A 4,OH,drums,Mic,,FALSE,\n")


# --- the reader ---------------------------------------------------------------

TEXTS = {
    "bare quote": BARE,
    "crlf": BARE.replace("\n", "\r\n"),
    "bom": "﻿" + BARE,
    "quoted cell with quotes and a line break":
        HEADER + 'AES50-A 1,Kick,drums,Mic,,FALSE,"in the ""kick"" port\nfront"\n'
        + "AES50-A 2,Snare,drums,Mic,,FALSE,\n",
    "blank lines": HEADER + "AES50-A 1,Kick,drums,Mic,,FALSE,\n\n\nAES50-A 2,Snare,drums,Mic,,FALSE,\n",
    "no final newline": HEADER + "AES50-A 1,Kick,drums,Mic,,FALSE,",
}


@pytest.mark.parametrize("text", TEXTS.values(), ids=TEXTS.keys())
def test_every_byte_is_in_a_record(text):
    assert "".join(r.raw + r.end for r in sheet_csv.scan(text)) == text


@pytest.mark.parametrize("text", TEXTS.values(), ids=TEXTS.keys())
def test_the_page_and_the_engine_read_the_same_rows(text):
    _header, records, _end = source_edit.read_records(text)
    engine = list(sheet_csv.dict_reader(text))
    assert [r.values for r in records] == [{k: v for k, v in row.items()} for row in engine]
    assert len(records) == len(input_list.parse_input_list(text, include_skipped=True))


def test_a_bare_quote_is_read_as_the_character_it_is():
    _header, records, _end = source_edit.read_records(BARE)
    assert [r.values["name"] for r in records] == ["Kick", "Snare", "Tom", "OH"]
    assert records[1].values["notes"] == '12" snare'


@pytest.mark.parametrize("text", TEXTS.values(), ids=TEXTS.keys())
def test_a_save_that_changes_nothing_is_the_file_itself(text):
    _header, records, _end = source_edit.read_records(text)
    rows = [{"line": i, "values": {}} for i in range(len(records))]
    assert source_edit.splice_input_list(text, rows, record_count=len(records))[0] == text


def test_an_edited_row_with_a_quote_is_written_quoted_and_the_others_keep_their_text():
    rows = [{"line": i, "values": {}} for i in range(4)]
    rows[1]["values"] = {"notes": '12" snare, top'}
    text, summary = source_edit.splice_input_list(BARE, rows, record_count=4)
    assert text == BARE.replace('12" snare\n', '"12"" snare, top"\n')
    assert summary["removed"] == 0


# --- what a Save refuses ------------------------------------------------------

def test_a_page_that_read_fewer_records_than_the_file_has_writes_nothing():
    with pytest.raises(source_edit.EditError) as caught:
        source_edit.splice_input_list(BARE, [{"line": 0, "values": {}},
                                             {"line": 1, "values": {}}], record_count=2)
    assert str(caught.value) == (
        "the page read 2 row(s) of input.csv, but the file has 4, so saving would remove "
        "rows the page never showed -- reload the page and make the change again")


UNREADABLE = (HEADER + "AES50-A 1,Kick,drums,Mic,,FALSE,\n"
              + 'AES50-A 2,Snare,drums,Mic,,FALSE,"12" snare\n'
              + "AES50-A 3,Tom,drums,Mic,,FALSE,\n")
NEVER_CLOSES = (HEADER + "AES50-A 1,Kick,drums,Mic,,FALSE,\n"
                + 'AES50-A 2,Snare,drums,Mic,,FALSE,"12 snare\n'
                + "AES50-A 3,Tom,drums,Mic,,FALSE,\n")


def test_a_cell_csv_cannot_read_is_refused_naming_its_line():
    assert sheet_csv.check(UNREADABLE, "input.csv").startswith(
        "input.csv, line 3: a cell starts with a quote that does not end where the cell ends.")
    assert sheet_csv.check(NEVER_CLOSES, "input.csv").startswith(
        "input.csv, line 3: a quote opens a cell and never closes, so every line after it "
        "(to line 4) would be read as one cell.")
    with pytest.raises(source_edit.EditError, match="input.csv, line 3"):
        source_edit.splice_input_list(UNREADABLE, [])
    with pytest.raises(input_list.InputListError, match="input list, line 3"):
        input_list.parse_input_list(NEVER_CLOSES)


def test_the_bus_sheet_splice_checks_the_same():
    text = "bus,name,notes\nBus 1,Drums,\"12\"\" drums\"\nBus 2,Vox,\nBus 3,Keys,\n"
    with pytest.raises(source_edit.EditError, match="2 row.s. of busses.csv, but the file has 3"):
        source_edit.splice_bus_sheet(text, [{"line": 0, "values": {}},
                                            {"line": 1, "values": {}}], record_count=2)
    assert source_edit.splice_bus_sheet(
        text, [{"line": i, "values": {}} for i in range(3)], record_count=3)[0] == text


# --- through the page's route -------------------------------------------------

@pytest.fixture
def show(tmp_path):
    directory = webui_tests._build_bundle(tmp_path, input_csv=BARE)
    app = create_app(initial_bundle=str(directory),
                     initial_conventions=str(webui_tests._house(tmp_path)))
    with fastapi_testclient.TestClient(app) as c:
        c.directory = directory
        yield c


def _save(c, rows, **over):
    source = c.get("/api/build/sources").json()["input_list"]
    body = {"expected_path": source["path"], "expected_sha256": source["sha256"],
            "expected_bundle": str(c.directory), "rows": rows,
            "record_count": len(source["records"])}
    body.update(over)
    return c.post("/api/build/input-list/save", json=body)


def test_the_verifiers_case_a_save_keeps_every_row(show):
    source = show.get("/api/build/sources").json()["input_list"]
    assert [r["values"]["name"] for r in source["records"]] == ["Kick", "Snare", "Tom", "OH"]
    r = _save(show, [{"line": 0, "values": {}}, {"line": 1, "values": {"model": "SM57"}},
                     {"line": 2, "values": {}}, {"line": 3, "values": {}}])
    assert r.status_code == 200, r.text
    after = (show.directory / "input.csv").read_text()
    assert after == BARE.replace(',FALSE,12" snare\n', 'SM57,FALSE,"12"" snare"\n')
    assert [row.name for row in input_list.parse_input_list(after)] == ["Kick", "Snare", "Tom", "OH"]


def test_a_save_from_a_page_that_saw_fewer_rows_writes_nothing(show):
    r = _save(show, [{"line": 0, "values": {}}, {"line": 1, "values": {"model": "SM57"}}],
              record_count=2)
    assert r.status_code == 409
    assert "the page read 2 row(s) of input.csv, but the file has 4" in r.json()["error"]
    assert (show.directory / "input.csv").read_text() == BARE


def test_a_save_of_a_file_with_an_unreadable_cell_writes_nothing(show):
    (show.directory / "input.csv").write_text(UNREADABLE)
    r = _save(show, [{"line": 0, "values": {"model": "Beta 91A"}}])
    assert r.status_code == 409 and "input.csv, line 3" in r.json()["error"]
    assert (show.directory / "input.csv").read_text() == UNREADABLE


def test_the_outputs_sheet_save_refuses_an_unreadable_file(show):
    path = show.directory / "outputs.csv"
    path.write_text('output,source,notes\nLCL 1,"Main 1" L,\n')
    sheet = show.get("/api/build/outputs-sheet").json()["outputs_sheet"]
    r = show.post("/api/build/outputs-sheet/save", json={
        "expected_sha256": sheet["sha256"], "expected_bundle": str(show.directory),
        "rows": [{"output": "LCL 1", "source": "Main 1 L", "notes": ""}]})
    assert r.status_code == 409 and "outputs.csv, line 2" in r.json()["error"]
    assert path.read_text() == 'output,source,notes\nLCL 1,"Main 1" L,\n'


def test_the_page_sends_what_it_read(show):
    shell = show.get("/static/shell.js").text
    setup = show.get("/static/setup.js").text
    assert "record_count: (source.records || []).length," in shell
    assert "record_count: ((busSheet.source && busSheet.source.records) || []).length," in setup


def test_in_chromium_step_02_shows_every_row_and_a_save_keeps_them(tmp_path, monkeypatch):
    from test_webui_ui_followups import _Browser, _open_step, _serve

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    directory = webui_tests._build_bundle(tmp_path, input_csv=BARE)
    app = create_app(initial_bundle=str(directory),
                     initial_conventions=str(webui_tests._house(tmp_path)))
    url, server, thread = _serve(app)
    try:
        with _Browser() as b:
            page = b.page(url, 1440)
            _open_step(page, "input-list")
            page.wait_for_selector("#input-rows tr")
            names = page.eval_on_selector_all(
                '#input-rows [data-col="name"]', "cells => cells.map(c => c.value)")
            assert names == ["Kick", "Snare", "Tom", "OH"]
            notes = page.eval_on_selector_all(
                '#input-rows [data-col="notes"]', "cells => cells.map(c => c.value)")
            assert notes[1] == '12" snare'
            cell = page.locator('#input-rows [data-col="model"]').nth(1)
            cell.fill("SM57")
            cell.dispatch_event("input")
            cell.dispatch_event("change")
            # The Save's own answer, not the button: the page disables Save the
            # moment it is pressed, before its request goes out, so a wait on the
            # button could read input.csv before the server had written it
            # (it did once, under a full parallel run).
            with page.expect_response(lambda r: r.url.endswith("/api/build/input-list/save"),
                                      timeout=20000) as saved:
                page.click("#input-save-btn")
            assert saved.value.ok, saved.value.text()
    finally:
        server.should_exit = True
        thread.join(timeout=5)
    after = (directory / "input.csv").read_text()
    assert [row.name for row in input_list.parse_input_list(after)] == ["Kick", "Snare", "Tom", "OH"]
    assert 'SM57,FALSE,"12"" snare"' in after
