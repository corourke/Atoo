"""Patch, in the browser and in the findings it returns: the preview shows only the change.

The page's review is "Changes, old -> new" and the count of writes; the change's notes, its
warnings and the pre-flight's verify are findings, said once; and while that preview stands the
Findings pane shows the plan as the change leaves it, the plan's own pre-flight set aside and
the subtitle saying which. Every show is built in the test; nothing under `examples/` is read.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from conftest import require_fastapi_testclient  # noqa: E402

fastapi_testclient = require_fastapi_testclient()

from atoo import desk_view, patch, webui  # noqa: E402
from test_webui_amend import _app, _bundle, desk, fake_model  # noqa: E402,F401
from test_webui_choosers import _chromium, _serve  # noqa: E402


# --- what a patch puts in the Findings pane ---------------------------------

def _payload(warnings):
    return {"counts": {"mismatch": 0, "unreadable": 0, "written": 0}, "flagged": [],
            "dry_run": True, "warnings": warnings}


def _review(**extra):
    return dict({"mode": "patch", "changes": [], "infos": [], "warnings": [],
                 "preflight": {}}, **extra)


def test_a_patch_s_notes_warnings_and_preflight_are_findings():
    review = _review(
        infos=["conventions: none"],
        warnings=["the model left bus 'X' with no output"],
        preflight={"verify": {"findings": [
            {"severity": "warning", "code": "bus.no-destination", "message": "bus feeds nothing",
             "where": "MON5"},
        ]}})
    found = [(f["severity"], f["code"], f["message"])
             for f in webui._patch_findings(review, None, "desk")]
    assert ("note", "patch.info", "conventions: none") in found
    assert ("warning", "patch.note", "the model left bus 'X' with no output") in found
    assert ("warning", "bus.no-destination", "bus feeds nothing") in found


def test_a_refused_patch_says_only_why():
    """A refused change leaves the plan as it was: its notes and the verify of a plan
    that will not be are not findings; the refusal is."""
    review = _review(infos=["conventions: none"],
                     preflight={"refusal": "refused\nLCL 3 is somebody else's",
                                "verify": {"findings": [
                                    {"severity": "error", "code": "patch.x", "message": "e"},
                                    {"severity": "warning", "code": "patch.y", "message": "w"}]}})
    codes = [f["code"] for f in webui._patch_findings(review, None, "desk")]
    assert codes == ["patch.preflight"]


def test_a_shared_socket_is_said_once_not_again_in_the_journal_s_words():
    review = _review(preflight={"verify": {"findings": [
        {"severity": "warning", "code": "patch.socket-shared",
         "message": "LCL 17 is also patched to 'OH'. One preamp between them.",
         "where": "T.Sax.patch"}]}})
    payload = _payload(["LCL 17 feeds 2 strips (OH, T.Sax) -- they share one head amp",
                        "LCL 18 feeds 2 strips (A, B) -- they share one head amp",
                        "aux 7 ('USB'): patched to group 'PLAY'"])
    messages = [f["message"] for f in webui._patch_findings(review, payload, "desk")]
    assert not any(m.startswith("LCL 17 feeds") for m in messages)
    # a socket verify did not name, and a warning of another kind, stay
    assert any(m.startswith("LCL 18 feeds") for m in messages)
    assert "aux 7 ('USB'): patched to group 'PLAY'" in messages


def test_a_full_amend_keeps_the_journal_s_words():
    review = dict(_review(), mode="amend")
    payload = _payload(["LCL 17 feeds 2 strips (OH, T.Sax) -- they share one head amp"])
    messages = [f["message"] for f in webui._patch_findings(review, payload, "desk")]
    assert any(m.startswith("LCL 17 feeds") for m in messages)


# --- the desk drawing marks what a patch edits ------------------------------

def test_an_edit_of_where_a_bus_goes_out_marks_that_bus_edited():
    after = {("bus", 5): {"name": "MON5", "colour": None},
             ("mtx", 1): {"name": "MAIN OUT", "colour": None},
             ("main", 1): {"name": "MAIN OUT", "colour": None}}
    bus = SimpleNamespace(key="busses", name="MON5", slot=None, writes=True)
    assert desk_view._edited_strip(bus, after) == ("bus", 5)
    # a name two strips of the kind share is not guessed at
    out = SimpleNamespace(key="outputs", name="MAIN OUT", slot=None, writes=True)
    assert desk_view._edited_strip(out, after) is None
    channel = SimpleNamespace(key="channels", name="Kick", slot="ch:12", writes=True)
    assert desk_view._edited_strip(channel, after) == ("ch", 12)
    assert desk_view._edited_strip(SimpleNamespace(key="busses", name="MON5", slot=None,
                                                   writes=False), after) is None


def test_a_patch_drawing_s_tiles_carry_their_rows_sockets_under_their_strip():
    drawing = {"mode": "patch", "sections": [
        {"kind": "bus", "title": "Buses", "count": 2,
         "strips": [{"n": 1, "name": "MON1", "colour": "red", "state": "used", "mark": "edit"},
                    {"n": 2, "name": None, "colour": None, "state": "free"}]},
        {"kind": "mtx", "title": "Matrices", "count": 1,
         "strips": [{"n": 1, "name": "MAIN OUT", "colour": None, "state": "used"}]}]}
    records = [
        {"address": "/io/out/SC/1/grp", "description": "bus 1 (MON1): output SC 1 -> off",
         "status": "dry_run", "prior_value": "BUS", "intended_value": "OFF", "would_change": True},
        {"address": "/io/out/SC/15/grp", "description": "output 'MAIN OUT': output SC 15 -> off",
         "status": "dry_run", "prior_value": "MTX", "intended_value": "OFF", "would_change": True},
        {"address": "/io/out/LCL/9/grp", "description": "LCL 9: somebody's", "status": "dry_run",
         "prior_value": "OFF", "intended_value": "OFF", "would_change": False},
    ]
    desk_view.patch_tiles(drawing, records)
    keys = [s["key"] for section in drawing["sections"] for s in section["strips"]]
    assert keys == ["bus/1", "bus/2", "mtx/1"]
    tiles = drawing["tiles"]
    assert [(r["section"], r["now"], r["after"]) for r in tiles["bus/1"]["rows"]] == [
        ("SC 1", "BUS", "OFF")]
    assert tiles["bus/1"]["changes"] == 1
    assert [r["section"] for r in tiles["mtx/1"]["rows"]] == ["SC 15"]
    # a socket row no strip owns keeps its own tile, and no link points at a socket tile
    assert "out/LCL" in tiles
    assert not any(link["key"].startswith("out/") for t in tiles.values() for link in t["links"])


# --- in Chromium ------------------------------------------------------------

@pytest.fixture
def removal(monkeypatch):
    change_set = patch.empty_change_set("Matrix 1 off")
    change_set["modify"] = [{"object": "output", "name": "Matrix 1", "change": "outputs taken off",
                             "fields": {"patch": None, "patches": []}}]
    return fake_model(monkeypatch, change_set)


def test_the_preview_shows_the_change_and_findings_show_the_plan_with_it(
        tmp_path, monkeypatch, desk, removal):
    chromium = _chromium()
    from playwright.sync_api import sync_playwright

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(webui, "_patch_model_state", lambda: (True, None))
    server, thread, url = _serve(_app(_bundle(tmp_path)))
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=chromium)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900}, color_scheme="dark")
                page.add_init_script("try { localStorage.setItem('atoo.demoPopupSeen', '1'); } catch (e) {}")
                page.goto(url)
                plain = page.locator("#dock-subtitle").inner_text()
                page.click("#nav-apply")
                page.click("#apply-mode-amend")
                page.fill("#patch-change-text", "Remove the outputs of Matrix 1")
                page.click("#patch-run-btn")
                page.wait_for_selector("#amend-edits:not([hidden])", timeout=60000)

                assert page.locator("#amend-will-title").inner_text().lower() == "changes, old → new"
                assert page.locator("#amend-edits-list li").all_inner_texts() == [
                    "output 'Matrix 1': out on LCL 7-8 -> none (LCL 7-8 off), "
                    "and it stays, with no output"]
                assert page.locator("#amend-edits-list li.is-live").count() == 0
                assert page.locator("#amend-strip-notes li").count() == 0
                assert page.locator("#amend-proof-line").is_hidden()
                assert page.locator("#amend-withheld").is_hidden()
                targets = page.locator("#amend-targets-line").inner_text()
                assert "will be written." in targets and "NOT" not in targets
                infos = page.locator("#amend-infos li").all_inner_texts()
                assert infos in ([], ["Notes on this change are in Findings."])

                subtitle = page.locator("#dock-subtitle").inner_text()
                assert "Patch preview" in subtitle and subtitle != plain
                found = page.evaluate("window.Atoo.findings()")
                assert any(f.get("code") == "patch.info" for f in found)
                assert not any(f.get("_producer") in ("plan", "build", "apply-preflight")
                               for f in found)

                # The edited tile opens Detail with what the change writes on it.
                page.click("#apply-desk button.desk-strip.is-edit")
                detail = page.locator("#dock-detail").inner_text()
                assert "LCL 7" in detail and "OFF" in detail and "will change" in detail

                page.click("#apply-mode-full")
                assert page.locator("#dock-subtitle").inner_text() == plain
                # back in Patch, the preview still standing: its state again
                page.click("#apply-mode-amend")
                assert page.locator("#dock-subtitle").inner_text() == subtitle
                page.click("#nav-build")
                assert page.locator("#dock-subtitle").inner_text() == plain
            finally:
                browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)
