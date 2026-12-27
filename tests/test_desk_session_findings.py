"""A desk session's findings: what a captured show said about
itself that it should not have, and what Build could not do.

- `OFF` in the input list's patch column unpatches a channel; clearing a
  patch in the table saves as `OFF` (item 2).
- A Matrix that never reaches an output is said so (item 4).
- An aux sent straight to Matrices that reach sockets is in the house sound
  (item 5).
- A capture's reading of the expansion bays is used (item 6).
- A socket past the end of a stage box is left out by a capture, an ERROR in
  verify, and an ERROR in the findings of a preview the apply refused (item 7).
- The pre-flight's run link and Re-check say they ran (item 3), and Add
  buttons sit under their tables (item 8).

The desk is the church's full-size WING, from its frozen snapshot
(`tests/fixtures/church-full-2026-10-24.snap`), with what is on its AES50 port
set in the test; the small plans are built here.
"""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from atoo import apply as apply_module
from atoo import capture, sheets
from atoo.apply import _build_write_targets
from atoo.diagnostics import Severity
from atoo.input_list import InputRow, check_patch, parse_input_list
from atoo.reply_expand import apply_unpatched_rows
from atoo.snapshot import load_snapshot
from atoo.verify_plan import stage_box_findings, verify_plan

from tests.test_unpatched_output import ROWS, _plan

CHURCH = Path(__file__).parent / "fixtures" / "church-full-2026-10-24.snap"


def _codes(result, code):
    return [f for f in result.findings if f.code == code]


# -- item 2: OFF in the patch column -----------------------------------------------

LIST = ("channel,patch,name,category,type,model,phantom\n"
        "1,LCL 1,Vox,vocals,Mic,,FALSE\n"
        "2,LCL 2,Sax,horns,Mic,,FALSE\n")


def _two_channel_plan() -> dict:
    plan = _plan({"type": "main", "index": 1})
    sax = copy.deepcopy(plan["channels"][0])
    sax.update(channel=2, name="Sax", source={**sax["source"], "input": "Sax"},
               patch={"group": "LCL", "sockets": [2], "stated": True})
    plan["channels"].append(sax)
    plan["outputs"]["Phones"]["patch"] = {"group": "LCL", "sockets": [3]}
    return plan


def test_off_in_the_patch_column_reads_as_unpatched_and_a_blank_does_not():
    blank, off = parse_input_list(LIST.replace("2,LCL 2,Sax", "2,OFF,Sax")
                                  .replace("1,LCL 1,Vox", "1,,Vox"))
    assert (blank.unpatched, blank.patch) == (False, "")
    assert (off.unpatched, off.patch) == (True, "")
    assert check_patch("off")["ok"] and check_patch("OFF")["patch"] == "OFF"


def test_a_save_of_off_unpatches_the_channel_and_says_so():
    after = LIST.replace("2,LCL 2,Sax", "2,OFF,Sax")
    result = sheets.overlay_inputs(_two_channel_plan(), LIST, after, [0, 1])
    assert result.refusals == []
    sax = result.plan["channels"][1]
    assert sax["patch"] is None and sax["source"]["unpatched"] == "input.csv"
    assert result.changes == ["CH 2 unpatched (was LCL 2)"]
    assert result.notes == ["CH 2 'Sax' is unpatched (was LCL 2): input.csv says OFF. Apply sets "
                            "its input to OFF."]
    # Patching it again takes the OFF back.
    again = sheets.overlay_inputs(result.plan, after, LIST, [0, 1])
    assert again.plan["channels"][1]["patch"]["sockets"] == [2]
    assert "unpatched" not in again.plan["channels"][1]["source"]


def test_a_blank_patch_cell_still_leaves_it_to_the_plan():
    """The sitting: the cell was cleared to blank, and the plan kept LCL 17.
    A blank keeps that meaning; only OFF unpatches."""
    result = sheets.overlay_inputs(_two_channel_plan(), LIST,
                                   LIST.replace("2,LCL 2,Sax", "2,,Sax"), [0, 1])
    assert result.plan["channels"][1]["patch"]["sockets"] == [2]


def test_an_unpatched_channel_is_info_in_verify_and_off_in_apply():
    result = sheets.overlay_inputs(_two_channel_plan(), LIST,
                                   LIST.replace("2,LCL 2,Sax", "2,OFF,Sax"), [0, 1])
    rows = parse_input_list(LIST.replace("2,LCL 2,Sax", "2,OFF,Sax"))
    verdict = verify_plan(result.plan, rows)
    assert verdict.ok
    (off,) = _codes(verdict, "patch.off")
    assert off.severity == Severity.NOTE
    assert off.message == ("ch 2 'Sax' is patched from nothing: input.csv says OFF, so Apply sets "
                           "its input to OFF")
    assert not _codes(verdict, "patch.missing")
    targets, warnings = _build_write_targets(result.plan, True)
    assert {t.address: t.compute_value(None) for t in targets}["/ch/2/in/conn/grp"] == "OFF"
    assert not [w for w in warnings if "Sax" in w], warnings


def test_two_strips_on_one_socket_clear_when_one_is_taken_off():
    """His case: CH 17 shared LCL 17 with another strip, and the warning stays
    until CH 17 is patched from nothing."""
    plan = _two_channel_plan()
    plan["channels"][1]["patch"] = {"group": "LCL", "sockets": [1], "stated": True}
    shared = LIST.replace("2,LCL 2,Sax", "2,LCL 1,Sax")
    assert _codes(verify_plan(plan, parse_input_list(shared)), "patch.socket-shared")
    off = shared.replace("2,LCL 1,Sax", "2,OFF,Sax")
    result = sheets.overlay_inputs(plan, shared, off, [0, 1])
    assert not _codes(verify_plan(result.plan, parse_input_list(off)), "patch.socket-shared")


def test_a_build_carries_out_off_over_the_reply():
    plan = _two_channel_plan()
    rows = parse_input_list(LIST.replace("2,LCL 2,Sax", "2,OFF,Sax"))
    findings = []
    assert apply_unpatched_rows(plan, rows, findings=findings) == 1
    assert plan["channels"][1]["patch"] is None
    assert [f.message for f in findings] == [
        "'Sax' is patched from nothing: the input list's patch column says OFF for 'Sax', so the "
        "reply's LCL 2 is not used. Apply sets its input to OFF."]


def test_the_table_saves_a_cleared_patch_as_off():
    """The browser code: a patch cell that held a socket and is cleared is
    sent as OFF."""
    js = (Path(__file__).parent.parent / "atoo" / "web" / "static" / "shell.js").read_text()
    start = js.index("function collectRows()")
    body = js[start:js.index("async function saveInputList()", start)]
    assert 'column === "patch" && !isNew && !input.value.trim()' in body
    assert 'values[column] = "OFF";' in body


# -- item 4: a Matrix that never reaches an output ----------------------------------


def test_a_matrix_with_no_socket_never_reaches_an_output():
    (warning,) = _codes(verify_plan(_plan({"type": "main", "index": 1}), ROWS), "output.no-patch")
    assert warning.message.startswith("never reaches an output: the Matrix is patched to no "
                                      "physical socket")


# -- item 5: an aux sent to the PA's Matrices -----------------------------------------


def _aux_plan(matrix_patch) -> dict:
    plan = _plan({"type": "main", "index": 1})
    plan["outputs"]["Phones"]["patch"] = matrix_patch
    plan["channels"].append({
        "channel": 1, "bank": "aux", "name": "Music",
        "source": {"input": "Music", "type": "Line", "stereo": False, "phantom": False},
        "patch": {"group": "AUX", "sockets": [1], "stated": True},
        "processing": {"hpf_hz": None, "preset": None}, "fader": {"fader_db": None, "muted": None},
        "dca": [], "mute_group": [], "bus_sends": [], "main_routes": [],
        "matrix_sends": [{"matrix": "Phones", "mode": "post", "level_db": None}],
    })
    return plan


def test_an_aux_sent_to_a_matrix_that_reaches_a_socket_is_in_the_house():
    plan = _aux_plan({"group": "LCL", "sockets": [3, 4]})
    assert not _codes(verify_plan(plan, None), "routing.channel-misses-main")


def test_an_aux_sent_only_to_a_matrix_with_no_socket_names_it():
    (warning,) = _codes(verify_plan(_aux_plan(None), None), "routing.channel-misses-main")
    assert warning.message == ("aux 1 'Music' reaches no Main: it has no Main route, and it sends "
                               "only to Matrices that reach no output socket (Phones), so it is "
                               "not in the front-of-house mix")


# -- items 6 and 7: what the capture read --------------------------------------------


@pytest.fixture(scope="module")
def s16_capture() -> capture.Capture:
    """The church desk with an S16 on AES50-A (16 inputs, 8 outputs) and a
    WING LIVE card in the bay."""
    state = capture.state_from_snap(load_snapshot(CHURCH), "wing-full")
    state.values.update({"/$stat/A/dev": "S16", "/$stat/B/dev": "", "/$stat/C/dev": "",
                         "/cards/$type": "WLIVE", "/$syscfg/opt_mod": "NONE"})
    return capture.capture_desk(state, console_model="wing-full", made_from="snap",
                                captured="2026-10-24")


def test_a_live_capture_asks_what_is_on_each_aes50_port():
    assert {("/$stat/A/dev", "s"), ("/$stat/B/dev", "s"), ("/$stat/C/dev", "s")} <= set(
        capture.capture_extra_addresses())


def test_the_capture_records_the_ports_and_the_bays(s16_capture):
    meta = s16_capture.plan["meta"]
    assert meta["aes50_devices"] == {"A": "S16", "B": "", "C": ""}
    assert meta["fitted_bays"] == {"CRD": "WLIVE", "MOD": "NONE"}


def test_the_capture_leaves_out_sockets_past_the_end_of_the_box(s16_capture):
    plan = s16_capture.plan
    inputs = [n for ch in plan["channels"] if ch["patch"]["group"] == "A"
              for n in ch["patch"]["sockets"]]
    assert inputs and max(inputs) <= 16
    from atoo.outputs_sheet import output_sources
    assert not [s for s in output_sources(plan) if s[0] == "A" and s[1] > 8]
    notes = "\n".join(s16_capture.notes)
    assert ("Left out of the sheets and the plan: AES50-A 33-40, which the desk lists a patch for "
            "but the S16 on AES50-A does not have (it has 8 outputs), so nothing can come out of "
            "them.") in notes
    assert "takes AES50-A 21, which the S16 on AES50-A does not have (it has 16 inputs)" in notes


def test_the_captured_show_verifies_with_no_stage_box_error(s16_capture):
    found = verify_plan(s16_capture.plan, None)
    assert not _codes(found, "patch.past-stage-box")
    assert not _codes(found, "patch.expansion-bay-not-checked")


def test_a_socket_past_the_box_is_an_error_naming_what_uses_it():
    plan = _plan({"type": "main", "index": 1})
    plan["channels"][0]["patch"] = {"group": "A", "sockets": [21], "stated": True}
    plan["outputs"]["Phones"]["patch"] = {"group": "A", "sockets": [41]}
    plan["meta"]["aes50_devices"] = {"A": "S16"}
    found = verify_plan(plan, None)
    assert not found.ok
    assert [(f.where, f.message) for f in _codes(found, "patch.past-stage-box")] == [
        ("channels[Vox].patch", "channel 'Vox' is patched from AES50-A 21, which the S16 on "
         "AES50-A does not have (it has 16 inputs), so it hears nothing"),
        ("direct_outputs[AES50-A 41]", "AES50-A 41 is patched as an output, and the S16 on "
         "AES50-A does not have it (it has 8 outputs), so nothing comes out of it")]
    # The same rows from a desk's own reading, for a plan that records none.
    del plan["meta"]["aes50_devices"]
    assert len(stage_box_findings(plan, {"A": "S16"})) == 2
    assert stage_box_findings(plan) == []


def test_the_pre_flight_uses_the_reading_an_apply_made_of_the_bar_desk(tmp_path, monkeypatch):
    """A preview refused on stage-box sockets leaves its reading behind, so
    the pre-flight counts the same sockets as ERRORs and says not
    applicable."""
    from conftest import require_fastapi_testclient

    client_module = require_fastapi_testclient()
    import json

    from atoo.webui import create_app

    plan = _plan({"type": "main", "index": 1})
    plan["outputs"]["Phones"]["patch"] = {"group": "A", "sockets": [41]}
    show = tmp_path / "show"
    show.mkdir()
    (show / "plan.json").write_text(json.dumps(plan))
    monkeypatch.setitem(apply_module.AES50_READINGS, "192.0.2.16", {"A": "S16", "B": "", "C": ""})
    app = create_app(initial_bundle=str(show), initial_console={"address": "192.0.2.16"})
    with client_module.TestClient(app) as client:
        body = client.get("/api/apply/preflight").json()
    assert body["ok"] is False and body["errors"] == 1
    assert any(f["code"] == "patch.past-stage-box" for f in body["findings"])


# -- items 3 and 8: the page -----------------------------------------------------------


def test_the_pre_flight_runs_where_you_are_and_says_when():
    static = Path(__file__).parent.parent / "atoo" / "web" / "static"
    apply_js = (static / "apply.js").read_text()
    shell_js = (static / "shell.js").read_text()
    assert 'label: `Run the pre-flight again (last run ${when})`' in apply_js
    assert 'run: "apply-preflight"' in apply_js
    assert 'preflightBadge.textContent = "Checking…";' in apply_js
    assert '"checked at " + clockTime(preflightAt)' in apply_js
    assert 'document.dispatchEvent(new CustomEvent("atoo:run", { detail: jump }));' in shell_js
    assert 'id="apply-preflight-when"' in (static / "shell.html").read_text()


# Each Add button sits under its own table, last in its box: checked in the
# browser, test_build_output_dom.py.


def test_the_dock_says_several_outputs_never_reach_an_output():
    """A grouped claim takes the plural verb, past a leading "never"."""
    js = (Path(__file__).parent.parent / "atoo" / "web" / "static" / "shell.js").read_text()
    assert "const m = /^(never )?(\\w+)\\b/.exec(claim || \"\");" in js
    assert '(m[1] || "") + PLURAL_VERBS[m[2]]' in js
    assert "(itemCount(finding) > 1 ? plural(claim) : claim)" in js
