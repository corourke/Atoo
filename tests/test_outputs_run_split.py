"""Build 04's Outputs table: an edit that breaks a run splits it.

A run is folded while its outputs and its sources both run on. An edit
inside one used to leave the fold as it was read and label it from its
first and last rows as they are now: USB 1-9 with its first row made USB 17
read "USB 17-9". Now the run is cut where its rows stop following on: the
edited row comes out on its own, the rows either side stay runs, and no
header is backwards or gapped. After a Save the table folds the file
afresh, the same way.

The show is the church desk's frozen capture (tests/fixtures), its
outputs.csv replaced in the test by one run, USB 1-9 fed from AES50-A 1-9.
Dark theme. Nothing reads `examples/`.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from test_webui_ui_followups import _Browser, _open_step, _serve, create_app, home  # noqa: E402,F401

SHEET = "output,source,notes\n" + "".join(f"USB {n},AES50-A {n},\n" for n in range(1, 10))

# The table as drawn: a folded or open run by its header, a row on its own by its socket.
DRAWN = """() => [...document.querySelectorAll('#plan-sockets-table tbody tr')].flatMap((tr) => {
  if (tr.classList.contains('out-run')) {
    return ['run ' + tr.querySelector('.col-out-output').innerText.trim()];
  }
  if (tr.classList.contains('out-row') && !tr.classList.contains('out-run-member')) {
    return ['row ' + tr.querySelector('[data-out-col="output"]').value];
  }
  return [];
})"""


@pytest.fixture
def served(home, tmp_path):
    from atoo import capture
    from atoo.snapshot import load_snapshot

    snap = Path(__file__).parent / "fixtures" / "church-full-2026-10-24.snap"
    state = capture.state_from_snap(load_snapshot(str(snap)), "wing-full")
    result = capture.capture_desk(state, console_model="wing-full", made_from="snap",
                                  captured="2026-10-24", snapshot="captures/church.snap")
    directory = tmp_path / "church"
    capture.write_bundle(copy.deepcopy(result), directory, evidence_name="church.snap",
                         evidence=b"{}")
    (directory / "outputs.csv").write_text(SHEET)
    app = create_app(initial_bundle=str(directory),
                     initial_plan=json.loads((directory / "plan.json").read_text()),
                     initial_plan_path=str(directory / "plan.json"))
    url, server, thread = _serve(app)
    yield url, directory
    server.should_exit = True
    thread.join(timeout=5)


def _edit(page, row: int, col: str, value: str) -> None:
    page.click('#plan-sockets-table button[data-out-toggle="USB 1"]')
    cell = f'#plan-sockets-table input[data-out-row="{row}"][data-out-col="{col}"]'
    page.fill(cell, value)
    page.dispatch_event(cell, "blur")


@pytest.mark.parametrize("row, col, value, drawn", [
    # the reported case: the first row moved
    (0, "output", "USB 17", ["row USB 17", "run USB 2-9"]),
    (4, "output", "USB 30", ["run USB 1-4", "row USB 30", "run USB 6-9"]),
    (8, "output", "USB 40", ["run USB 1-8", "row USB 40"]),
    # a source that no longer follows on cuts the run the same way
    (2, "source", "AES50-B 7", ["run USB 1-2", "row USB 3", "run USB 4-9"]),
], ids=["first", "middle", "last", "source"])
def test_an_edit_that_breaks_a_run_splits_it(served, row, col, value, drawn):
    url, _directory = served
    with _Browser() as b:
        page = b.page(url, 1440)
        _open_step(page, "plan")
        page.wait_for_selector("#plan-sockets-table tr.out-run")
        assert page.evaluate(DRAWN) == ["run USB 1-9"]
        _edit(page, row, col, value)
        page.wait_for_function(f"() => ({DRAWN})().length === {len(drawn)}", timeout=10000)
        assert page.evaluate(DRAWN) == drawn
        headers = [d for d in page.evaluate(DRAWN) if d.startswith("run ")]
        for header in headers:
            first, last = header.split(" ")[-1].split("-")
            assert int(first) < int(last), header


def test_after_a_save_the_table_folds_what_was_saved(served):
    url, directory = served
    with _Browser() as b:
        page = b.page(url, 1440)
        _open_step(page, "plan")
        page.wait_for_selector("#plan-sockets-table tr.out-run")
        _edit(page, 0, "output", "USB 17")
        page.wait_for_function(f"() => ({DRAWN})().length === 2", timeout=10000)
        page.click("[data-out-save]")
        page.wait_for_function(
            "() => !document.querySelector('[data-out-save]') || "
            "document.querySelector('[data-out-save]').hidden", timeout=20000)
        # A Save writes the sheet in the desk's socket order, and the table
        # folds that afresh once the plan it updated is drawn again (Save
        # hides as soon as the request answers, a moment before that).
        page.wait_for_function(
            f"() => JSON.stringify(({DRAWN})()) === JSON.stringify(['run USB 2-9', 'row USB 17'])",
            timeout=10000)
    lines = (directory / "outputs.csv").read_text().splitlines()
    assert lines[1].startswith("USB 2,AES50-A 2") and lines[-1].startswith("USB 17,AES50-A 1")
