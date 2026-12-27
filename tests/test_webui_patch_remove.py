"""Patch, in the browser: a change that takes an output away.

In Chromium against a simulated desk with a fake model, as the other Patch screens are: the change
is previewed from the Patch box's own button, the Edited list says the output's sockets before and
after in one plain line (no JSON), and the review has something to write. Every show is built in
the test; nothing under `examples/` is read.
"""

from __future__ import annotations

import pytest

from conftest import require_fastapi_testclient  # noqa: E402

fastapi_testclient = require_fastapi_testclient()

from atoo import patch, webui  # noqa: E402
from test_webui_amend import _app, _bundle, desk, fake_model  # noqa: E402,F401
from test_webui_choosers import _chromium, _serve  # noqa: E402


@pytest.fixture
def removal(monkeypatch):
    change_set = patch.empty_change_set("Matrix 1 off")
    change_set["modify"] = [{"object": "output", "name": "Matrix 1", "change": "outputs taken off",
                             "fields": {"patch": None, "patches": []}}]
    return fake_model(monkeypatch, change_set)


def test_a_removal_previews_from_the_patch_box_and_reads_in_words(tmp_path, monkeypatch, desk, removal):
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
                page.click("#nav-apply")
                page.click("#apply-mode-amend")
                assert page.locator("#apply-preview-btn").is_hidden()
                page.fill("#patch-change-text", "Remove the outputs of Matrix 1")
                page.click("#patch-run-btn")
                page.wait_for_selector("#amend-edits:not([hidden])", timeout=60000)
                lines = page.locator("#amend-edits-list li").all_inner_texts()
                assert lines == ["output 'Matrix 1': out on LCL 7-8 -> none (LCL 7-8 off), "
                                 "and it stays, with no output"]
                notes = page.locator("#amend-infos").inner_text()
                assert "{" not in "".join(lines) + notes
                assert "the change edits" not in notes and "PHYSICAL patch change" not in notes
                assert not page.locator("#amend-targets-line").inner_text().startswith("0 address")
                assert page.locator("#patch-run-btn").text_content() == "Preview again"
            finally:
                browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)
