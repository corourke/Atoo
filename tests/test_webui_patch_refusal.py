"""A refused Patch preview says why, where it points.

A change whose changed plan does not verify is refused. Its refusal line
said the errors were "listed above", but the Findings pane carried only the
refusal, the pre-flight panel listed none of them for a patch, and the
drawing's tiles opened nothing. Now the errors are findings, each with its
own place, above the refusal; the refusal says they are in Findings; the
panel lists them under its own refusal text, which says "below"; and the
tiles open Detail with what the change would have written, now -> after,
with each error on the strips it names. A drawing with nothing planned for
it still says, in the legend, why its tiles open nothing.

The show is the frozen applied plan, built in the test, and the model's
reply is canned: two wedges on LCL 7 and 8, the sockets Matrix 1 already
goes out on, so the pre-flight's verify refuses with two errors -- the shape
of the change that was refused at the desk. Nothing reads `examples/`.
"""

from __future__ import annotations

import copy

from conftest import require_fastapi_testclient  # noqa: E402

fastapi_testclient = require_fastapi_testclient()

from atoo import desk_view, patch, plan_schema, webui  # noqa: E402
from test_webui_amend import _app, _bundle, _preview, desk, fake_model  # noqa: E402,F401
from test_webui_choosers import _chromium, _serve  # noqa: E402

TEXT = "Add two wedges on local outputs 7 and 8"


def _wedge(socket: int) -> dict:
    bus = copy.deepcopy(plan_schema.EXAMPLE_BUS)
    bus["destination"]["label"] = f"Wedge {socket}"
    bus["destination"]["patch"] = {"group": "LCL", "sockets": [socket], "stated": True}
    bus.update(dca=[], provenance=TEXT, inferred=[])
    return bus


def _colliding_wedges() -> dict:
    """Two wedges on LCL 7 and 8, where Matrix 1 already goes out."""
    change_set = patch.empty_change_set("Wedges")
    change_set["add"]["busses"] = {"Wedge 1": _wedge(7), "Wedge 2": _wedge(8)}
    return change_set


# --- what the Findings pane gets --------------------------------------------

def _review(**preflight):
    return {"mode": "patch", "changes": [], "infos": ["a note"], "warnings": ["a warning"],
            "preflight": preflight}


def test_a_refused_patch_s_errors_are_findings_above_the_refusal():
    review = _review(
        refusal="Refusing to write this change: the changed plan does not verify against "
                "the desk -- 2 error(s), listed above. Nothing was written.",
        refusal_code="amend.verify-failed",
        verify={"findings": [
            {"severity": "error", "code": "patch.contradicts-input-list", "message": "e1",
             "where": "channels[Kick].patch"},
            {"severity": "warning", "code": "patch.socket-shared", "message": "w"},
            {"severity": "error", "code": "patch.contradicts-input-list", "message": "e2",
             "where": "channels[Snare].patch"}]})
    found = webui._patch_findings(review, None, "desk")
    assert [(f["code"], f["message"]) for f in found] == [
        ("patch.contradicts-input-list", "e1"), ("patch.contradicts-input-list", "e2"),
        ("amend.verify-failed",
         "Refusing to write this change: the changed plan does not verify against the desk "
         "-- 2 error(s), in Findings above this line. Nothing was written.")]
    # each keeps its own place, so the pane can jump to it
    assert [f.get("where") for f in found[:2]] == ["channels[Kick].patch", "channels[Snare].patch"]
    assert found[-1]["fix"].startswith("each error is a finding above this one")
    # a refused change's notes and warnings stay out
    assert not any(f["code"] in ("patch.info", "patch.note", "patch.socket-shared")
                   for f in found)


def test_a_socket_refusal_keeps_its_own_words_and_stands_alone():
    """It names the sockets itself; verify's out-of-range error would say it twice."""
    review = _review(refusal="LCL 30 does not exist on the desk.",
                     refusal_code="amend.socket-missing-on-desk",
                     verify={"findings": [{"severity": "error",
                                           "code": "patch.socket-out-of-range",
                                           "message": "LCL 30 is out of range"}]})
    [found] = webui._patch_findings(review, None, "desk")
    assert found["message"] == "LCL 30 does not exist on the desk."
    assert "pre-flight panel lists every socket" in found["fix"]


def test_a_refused_drawing_says_why_its_tiles_open_nothing():
    note = webui._no_tiles_note({"preflight": {"refusal": "no"}, "changes": []})
    assert note.startswith("This change was refused, so it writes nothing")
    assert "Findings says why" in note


def test_the_page_lists_a_patch_s_errors_and_says_below():
    """The served assets: the panel lists a refused patch's errors and says
    where they are; the legend draws the drawing's own note."""
    with fastapi_testclient.TestClient(webui.create_app()) as c:
        amend = c.get("/static/amend.js").text
        apply = c.get("/static/apply.js").text
    assert '.replace(", listed above.", ", listed below.")' in amend
    errors = amend.index('(verify.errors || []).forEach')
    assert errors < amend.index("if (isPatch(review)) return;", errors - 400)
    assert "drawing.tiles_note" in apply
    # a refused drawing's tiles: the error outline, Detail's refusal and errors
    assert 'if (strip.errors) cls += " has-error";' in apply
    assert '"detail-refused"' in apply and '"detail-errors"' in apply
    assert '" would change • "' in apply


# --- end to end, through the run --------------------------------------------

def test_a_refused_preview_returns_its_errors_and_tiles_that_open(
        tmp_path, monkeypatch, desk):
    fake_model(monkeypatch, _colliding_wedges())
    monkeypatch.setattr(webui, "_patch_model_state", lambda: (True, None))
    with fastapi_testclient.TestClient(_app(_bundle(tmp_path))) as c:
        status = _preview(c, TEXT)
    review = status["review"]
    assert review["preflight"]["refusal_code"] == "amend.verify-failed"
    codes = [f["code"] for f in status["findings"]]
    refusal = codes.index("amend.verify-failed")
    assert codes[:refusal].count("output.socket-collision") == 2
    assert "in Findings above this line" in status["findings"][refusal]["message"]
    drawing = review["desk"]
    assert drawing["refused"] is True and "tiles_note" not in drawing
    wedge = drawing["tiles"]["bus/13"]
    assert ("/bus/13/name" in [r["address"] for r in wedge["rows"]] and wedge["changes"]
            and len(wedge["errors"]) == 1 and "LCL output 7" in wedge["errors"][0])
    # Matrix 1, which the wedges collide with, shows both errors and writes nothing
    assert len(drawing["tiles"]["mtx/1"]["errors"]) == 2


def test_in_chromium_the_refusal_its_errors_and_its_tiles_agree(tmp_path, monkeypatch, desk):
    chromium = _chromium()
    from playwright.sync_api import sync_playwright

    fake_model(monkeypatch, _colliding_wedges())
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(webui, "_patch_model_state", lambda: (True, None))
    server, thread, url = _serve(_app(_bundle(tmp_path)))
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=chromium)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900},
                                        color_scheme="dark")
                page.add_init_script(
                    "try { localStorage.setItem('atoo.demoPopupSeen', '1'); } catch (e) {}")
                page.goto(url)
                page.click("#nav-apply")
                page.click("#apply-mode-amend")
                page.fill("#patch-change-text", TEXT)
                page.click("#patch-run-btn")
                page.wait_for_selector("#amend-preflight:not([hidden])", timeout=60000)

                refusal = page.locator("#amend-preflight-refusal").inner_text()
                assert "2 error(s), listed below." in refusal
                notes = page.locator("#amend-preflight-notes li.is-error").all_inner_texts()
                assert len(notes) == 2 and all("is claimed by 2 sources at once" in n for n in notes)

                found = page.evaluate("window.Atoo.findings()")
                codes = [f.get("code") for f in found]
                assert codes.count("output.socket-collision") == 2
                assert any("in Findings above this line" in (f.get("message") or "")
                           for f in found if f.get("code") == "amend.verify-failed")

                legend = page.locator("#apply-desk-legend").inner_text()
                assert "tiles open nothing" not in legend
                assert "an error refuses this change here" in legend
                assert page.locator("#apply-desk button.desk-strip.has-error").count() == 3

                # The wedge's tile opens Detail: what it would have written, and why not.
                page.click('#apply-desk button[data-key="bus/13"]')
                detail = page.locator("#dock-detail").inner_text()
                assert "This change was refused, so nothing will be written" in detail
                assert "LCL output 7 is claimed by 2 sources at once" in detail
                assert "would change" in detail and "Wedge 1" in detail
            finally:
                browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)


# --- a refused preview's tiles open Detail (reopened) ----------

def test_the_errors_go_on_the_strips_they_name():
    drawing = {"mode": "patch", "sections": [
        {"kind": "bus", "title": "Buses", "count": 2,
         "strips": [{"n": 13, "name": "Wedge 1", "state": "unknown", "mark": "new"},
                    {"n": 14, "name": "Wedge 2", "state": "unknown", "mark": "new"}]},
        {"kind": "mtx", "title": "Matrices", "count": 1,
         "strips": [{"n": 1, "name": "Matrix 1", "state": "used"}]}]}
    rows = [{"address": "/bus/13/name", "description": "bus 13 (Wedge 1): name",
             "status": "dry_run", "prior_value": "", "intended_value": "Wedge 1",
             "would_change": True}]
    errors = [{"severity": "error", "code": "output.socket-collision", "where": "busses[Wedge 1]",
               "message": "LCL output 7 is claimed by 2 sources at once -- busses[Wedge 1] and "
                          "outputs[Matrix 1]"}]
    desk_view.patch_tiles(drawing, rows, errors)
    tiles = drawing["tiles"]
    assert tiles["bus/13"]["changes"] == 1 and tiles["bus/13"]["errors"] == [errors[0]["message"]]
    # the output it collides with carries it too, with nothing to write
    assert tiles["mtx/1"]["errors"] == [errors[0]["message"]] and tiles["mtx/1"]["rows"] == []
    assert "errors" not in tiles.get("bus/14", {})
    strips = {s["key"]: s for section in drawing["sections"] for s in section["strips"]}
    assert strips["bus/13"]["errors"] == 1 and strips["mtx/1"]["errors"] == 1
    assert "errors" not in strips["bus/14"]


def test_the_command_s_review_carries_what_a_refused_change_would_write(
        tmp_path, monkeypatch, capsys):
    """`atoo patch --review-json`: a change the pre-flight refuses has no
    preview journal, so the review carries its planned writes -- read from
    the desk when there is one, now -> after."""
    from atoo import cli
    from test_amend import DeskConsole, applied_plan
    from test_amend_plan_json import _seed
    from test_patch_input_list import _model, _review as _cli_review, _show

    console = DeskConsole(_seed(applied_plan()))
    console.close = lambda: None
    monkeypatch.setattr(cli, "_open_console", lambda args: console)
    _model(monkeypatch, _colliding_wedges())
    code, review, _said = _cli_review(_show(tmp_path, input_list=None), tmp_path, capsys)
    assert code == 2 and review["preflight"]["refusal_code"] == "amend.verify-failed"
    planned = {row["address"]: row for row in review["planned"]}
    assert planned["/bus/13/name"]["intended_value"] == "Wedge 1"
    assert planned["/bus/14/name"]["intended_value"] == "Wedge 2"
    assert all(row["status"] == "dry_run" and "prior_value" in row for row in planned.values())


def test_a_change_whose_scope_the_applied_plan_also_writes_is_refused_in_the_dock():
    review = {"mode": "patch", "changes": [], "collisions": ["/ch/1/fdr", "/ch/2/fdr"]}
    [found] = webui._patch_findings(review, None, "desk")
    assert (found["severity"], found["code"]) == ("error", "patch.collision")
    assert found["message"].startswith("2 address(es) in this change's scope")


def test_a_strip_the_change_does_not_own_moving_across_the_write_is_an_error():
    review = {"mode": "patch", "changes": [], "proof": {"moved": ["/ch/9/fdr"]}}
    [found] = webui._patch_findings(review, None, "desk")
    assert (found["severity"], found["code"]) == ("error", "patch.moved")
    assert "the run log names each one" in found["fix"]


def test_an_undo_whose_reversals_did_not_land_says_so_in_the_dock():
    [found] = webui._undo_findings({"outcome": "did-not-land", "counts": {"did-not-land": 3}})
    assert (found["severity"], found["code"]) == ("error", "undo.did-not-land")
    assert found["message"].startswith("3 reversal(s) did not land")
