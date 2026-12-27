"""A channel named on its input socket is drawn in the plan, with that name.

A captured channel whose name the desk showed from its input socket
(`name_on: "socket"`) writes no strip name, so a plan that gives it no
colour either drew it in Apply's Preview as "—", dashed like a strip not in
the plan. A plan channel is in the plan whatever it writes, and its tile
shows the name the desk shows. The plan is the suite's frozen applied show,
changed in the test; nothing reads `examples/`.
"""

from __future__ import annotations

import copy

import pytest

from conftest import require_fastapi_testclient  # noqa: E402

fastapi_testclient = require_fastapi_testclient()

from atoo import desk_view  # noqa: E402
from test_webui_apply import CLEAN_PLAN, _app, _bundle, _seeded_state, desk  # noqa: E402,F401
from test_webui_choosers import _chromium, _serve  # noqa: E402


def _captured_plan() -> tuple[dict, dict, dict]:
    """The applied show with its first channel named on its socket and its
    second captured with no name, neither with a colour."""
    plan = copy.deepcopy(CLEAN_PLAN)
    socket_named, unnamed = plan["channels"][0], plan["channels"][1]
    for channel in (socket_named, unnamed):
        channel.pop("color", None)
    socket_named["name_on"] = "socket"
    unnamed["name_on"] = "none"
    return plan, socket_named, unnamed


def _strip(drawing: dict, kind: str, n: int) -> dict:
    [section] = [s for s in drawing["sections"] if s["kind"] == kind]
    return section["strips"][n - 1]


def test_a_socket_named_channel_is_in_the_plan_with_the_name_the_desk_shows():
    plan, socket_named, unnamed = _captured_plan()
    faces = desk_view.plan_faces(plan)
    bank = socket_named.get("bank") or "ch"
    assert faces[(bank, socket_named["channel"])]["name"] == socket_named["name"]
    drawing = desk_view.full_build_desk(plan)
    strip = _strip(drawing, bank, socket_named["channel"])
    assert strip["state"] == "plan" and strip["name"] == socket_named["name"]
    # captured with no name: in the plan, and nothing to show
    strip = _strip(drawing, unnamed.get("bank") or "ch", unnamed["channel"])
    assert strip["state"] == "plan" and strip["name"] is None


def test_a_strip_name_the_plan_writes_still_wins():
    plan = copy.deepcopy(CLEAN_PLAN)
    channel = plan["channels"][0]
    faces = desk_view.plan_faces(plan)
    assert faces[(channel.get("bank") or "ch", channel["channel"])]["name"] == channel["name"]


def test_a_strip_the_plan_has_no_channel_for_is_still_not_in_it():
    plan, _socket_named, _unnamed = _captured_plan()
    used = {(c.get("bank") or "ch", c["channel"]) for c in plan["channels"]}
    free = next(n for n in range(1, 41) if ("ch", n) not in used)
    assert _strip(desk_view.full_build_desk(plan), "ch", free)["state"] == "unused"


def test_in_chromium_the_preview_names_the_socket_named_channel(tmp_path, monkeypatch, desk):
    chromium = _chromium()
    from playwright.sync_api import sync_playwright

    plan, socket_named, _unnamed = _captured_plan()
    desk.next_state = _seeded_state(plan)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    server, thread, url = _serve(_app(_bundle(tmp_path, plan), plan=plan))
    key = f"{socket_named.get('bank') or 'ch'}/{socket_named['channel']}"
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
                page.click("#apply-preview-btn")
                tile = page.locator(f'#apply-desk button[data-key="{key}"]')
                tile.wait_for(timeout=60000)
                assert tile.locator(".desk-strip-name").inner_text() == socket_named["name"]
                classes = tile.get_attribute("class")
                assert "is-free" not in classes and "is-unused" not in classes
                tile.click()
                detail = page.locator("#dock-detail .detail-id").inner_text()
                assert socket_named["name"] in detail and "not in the plan" not in detail
            finally:
                browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)
