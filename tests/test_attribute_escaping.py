"""Text from a show's files is drawn as text, in an attribute too.

Build's step 04 and the Watch page build some of their markup as strings,
escaping each value with one helper. A value goes into text and into quoted
attribute values alike, so the helper escapes both quote characters as well
as `&`, `<` and `>`. Here a cell holding both quote characters and an
attribute-shaped fragment is drawn by the page: it reads as typed, and no
element gains an attribute the page did not write. The show is the church
desk's frozen capture (tests/fixtures), its sheets changed in the test;
nothing reads `examples/`.
"""

from __future__ import annotations

import copy
import csv
import io
import json
import re
from pathlib import Path

from conftest import require_fastapi_testclient  # noqa: E402

fastapi_testclient = require_fastapi_testclient()

# Both quote characters, and a fragment shaped like an attribute.
TEXT = """Kick "in" 'out' x" onclick="window.__atoo_attr=1" data-atoo-extra="1"""


def _rewrite(path: Path, edit) -> None:
    rows = list(csv.reader(io.StringIO(path.read_text(), newline="")))
    edit(rows)
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(rows)
    path.write_text(out.getvalue())


def _church(tmp_path) -> Path:
    from atoo import capture
    from atoo.snapshot import load_snapshot

    snap = Path(__file__).parent / "fixtures" / "church-full-2026-10-24.snap"
    state = capture.state_from_snap(load_snapshot(str(snap)), "wing-full")
    result = capture.capture_desk(state, console_model="wing-full", made_from="snap",
                                  captured="2026-10-24", snapshot="captures/church.snap")
    directory = tmp_path / "church"
    capture.write_bundle(copy.deepcopy(result), directory, evidence_name="church.snap",
                         evidence=b"{}")

    def name_first_input(rows):
        rows[1][rows[0].index("name")] = TEXT

    def note_first_bus(rows):
        rows[1][rows[0].index("notes")] = TEXT

    _rewrite(directory / "input.csv", name_first_input)
    _rewrite(directory / "busses.csv", note_first_bus)
    return directory


def test_build_and_watch_build_their_pages_as_elements_with_no_escaper():
    """Build 04 and Watch are built as elements: neither has an
    escaper left, nor writes markup from a string. What each draws is checked
    in the browser (test_build_output_dom.py and the table tests)."""
    from atoo.webui import create_app

    with fastapi_testclient.TestClient(create_app()) as c:
        setup = c.get("/static/setup.js").text
        watch = c.get("/static/watch.js").text
    assert "function esc(" not in setup and "innerHTML" not in setup
    assert "escapeHtml" not in watch and "function esc(" not in watch


def test_the_startup_blob_escapes_markup_characters(tmp_path):
    from atoo.webui import create_app

    directory = _church(tmp_path)
    plan = json.loads((directory / "plan.json").read_text())
    plan["channels"][0]["name"] = "</script><!--<script>"
    app = create_app(initial_bundle=str(directory), initial_plan=plan,
                     initial_plan_path=str(directory / "plan.json"))
    with fastapi_testclient.TestClient(app) as c:
        page = c.get("/").text
    assert "</script><!--" not in page
    assert "\\u003c/script\\u003e\\u003c!--" in page


def test_in_chromium_step_04_draws_the_text_as_typed_and_adds_no_attribute(tmp_path, monkeypatch):
    from atoo.webui import create_app
    from test_webui_ui_followups import _Browser, _open_step, _serve

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    directory = _church(tmp_path)
    app = create_app(initial_bundle=str(directory),
                     initial_plan=json.loads((directory / "plan.json").read_text()),
                     initial_plan_path=str(directory / "plan.json"))
    url, server, thread = _serve(app)
    try:
        with _Browser() as b:
            page = b.page(url, 1440)
            _open_step(page, "plan")
            page.wait_for_selector("#plan-channels-table tbody tr")
            page.wait_for_selector("#plan-busses-block")
            # Open every fold, so the detail rows are drawn too.
            page.evaluate("""() => document.querySelectorAll(
                '#panel-plan button[aria-expanded="false"]').forEach((b) => b.click())""")
            page.wait_for_timeout(300)
            # Hover and click over the tables, as a person would.
            for selector in ("#plan-channels-table", "#plan-busses-block"):
                page.hover(selector)
            extra = page.evaluate("""() => [...document.querySelectorAll('*')].flatMap((el) =>
                [...el.attributes].map((a) => a.name)
                  .filter((n) => n.startsWith('on') || n === 'data-atoo-extra')
                  .map((n) => el.tagName + ' ' + n))""")
            assert extra == []
            assert page.evaluate("() => window.__atoo_attr") is None
            values = page.eval_on_selector_all(
                "#panel-plan input", "els => els.map((e) => e.value)")
            # The input row's name and the bus sheet's notes cell, as typed.
            assert values.count(TEXT) >= 2, [v for v in values if "Kick" in v]
    finally:
        server.should_exit = True
        thread.join(timeout=5)


# ---- markup in a name is text (the durable half) --------------------
#
# Build 04's Channels table and Watch's findings table are built as elements:
# a name reaches the page only as a text node or an attribute value. A name
# holding a whole element is shown as typed, and the element never exists.

IMG = '<img src=x onerror="window.__atoo_img=1"> Kick'
DESK_IMG = "<img src=x>TONE"


def _church_named(tmp_path):
    from atoo import capture
    from atoo.snapshot import load_snapshot

    snap = Path(__file__).parent / "fixtures" / "church-full-2026-10-24.snap"
    state = capture.state_from_snap(load_snapshot(str(snap)), "wing-full")
    result = capture.capture_desk(state, console_model="wing-full", made_from="snap",
                                  captured="2026-10-24", snapshot="captures/church.snap")
    directory = tmp_path / "church"
    capture.write_bundle(copy.deepcopy(result), directory, evidence_name="church.snap",
                         evidence=b"{}")
    plan = json.loads((directory / "plan.json").read_text())
    first = plan["channels"][0]
    old = first["name"]
    first["name"] = IMG
    (directory / "plan.json").write_text(json.dumps(plan))

    def rename(rows):
        col = rows[0].index("name")
        for row in rows[1:]:
            if row[col] == old:
                row[col] = IMG
    _rewrite(directory / "input.csv", rename)

    def name_first_bus(rows):
        rows[1][rows[0].index("name")] = IMG
    _rewrite(directory / "busses.csv", name_first_bus)
    return directory, state


def _no_img(page, where):
    assert page.eval_on_selector_all(f"{where} img", "els => els.length") == 0
    assert page.evaluate("() => window.__atoo_img") is None


def test_in_chromium_a_name_holding_an_element_is_text_in_build_04_and_watch(tmp_path, monkeypatch):
    from atoo import webui
    from atoo.webui import create_app
    from test_webui_ui_followups import _Browser, _open_step, _serve

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    directory, state = _church_named(tmp_path)
    # A desk holds 16 characters of a name: an element still fits. "TONE"
    # (a socket's name, which its strip takes) is one Watch has a finding
    # about on this desk.
    desk = copy.deepcopy(state)
    address = next(a for a, v in desk.values.items() if a.endswith("/name") and v == "TONE")
    desk.values[address] = DESK_IMG
    monkeypatch.setattr(webui, "console_provider_factory",
                        lambda address, **kw: ((lambda names=None: copy.deepcopy(desk)), None))
    app = create_app(initial_bundle=str(directory),
                     initial_plan=json.loads((directory / "plan.json").read_text()),
                     initial_plan_path=str(directory / "plan.json"))
    url, server, thread = _serve(app)
    try:
        with _Browser() as b:
            page = b.page(url, 1440)
            _open_step(page, "plan")
            page.wait_for_selector("#plan-channels-table tbody tr")
            page.evaluate("""() => document.querySelectorAll(
                '#plan-channels-table button[aria-expanded="false"]').forEach((b) => b.click())""")
            page.wait_for_timeout(300)
            page.evaluate("""() => document.querySelectorAll(
                '#panel-plan button.row-expand-btn[aria-expanded="false"]').forEach((b) => b.click())""")
            _no_img(page, "#panel-plan")
            # The bus sheet's Name cell, as typed (Busses is built as elements too).
            assert IMG in page.eval_on_selector_all("#plan-busses-table input[data-bus-col='name']",
                                                    "els => els.map((e) => e.value)")
            # The plan's name, in the open row's Strip line, as typed.
            assert IMG in page.eval_on_selector("#plan-channels-table", "t => t.textContent")
            assert IMG in page.eval_on_selector_all("#plan-channels-table input",
                                                    "els => els.map((e) => e.value)")
            row = page.query_selector("#plan-channels-table tr[data-kind='channel']")
            assert row.get_attribute("data-name") == IMG

            r = page.request.post(url + "api/watch/start", data={
                "source": "console", "console": "192.0.2.1", "interval": 0.2})
            assert r.ok, r.text()
            page.evaluate("window.Atoo.activateMode('watch')")
            page.wait_for_function("() => document.querySelector('#alert-table tbody') && "
                                   "document.querySelector('#alert-table tbody').innerText"
                                   ".includes('<img src=x>')", timeout=20000)
            _no_img(page, "#alert-table")
            # Each row is the table's own cells: the hide box in the first,
            # the large severity tag, the finding's claim.
            first = page.evaluate("""() => { const tr = document.querySelector('#alert-table tbody tr');
                return [tr.cells[0].className, !!tr.cells[0].querySelector('input[type=checkbox]'),
                        tr.querySelector('.sev').className, !!tr.querySelector('.row-claim').textContent]; }""")
            assert first[0] == "col-hide" and first[1] and first[3]
            assert first[2].startswith("sev big") and " sev-" in first[2]
            assert DESK_IMG in page.eval_on_selector("#alert-table", "t => t.textContent")
            page.request.post(url + "api/watch/stop")
    finally:
        server.should_exit = True
        thread.join(timeout=5)


TABLE_FUNCTIONS = ("channelTable", "channelRows", "sheetCells", "planOnlyCells", "inputDetail",
                   "channelDetail", "busSheetRows", "busCell", "busDetail", "busTableHead", "busTable",
                   "outputTable", "busOutputBadges", "userTable", "userSelect", "outputsTable",
                   "outRowEls", "outRunEl", "outSwatch", "outObjectName", "removeCell", "removedTag")


def _function(js, name):
    start = js.index(f"function {name}(")
    return js[start:js.index("\n  }\n", start)]


def test_the_plan_tables_and_watchs_rows_build_no_markup_from_strings():
    """What is built as elements stays that way: no escape helper and no
    `innerHTML` in the functions that draw Build 04's tables and Watch's
    findings rows."""
    from atoo.webui import create_app

    with fastapi_testclient.TestClient(create_app()) as c:
        setup = c.get("/static/setup.js").text
        watch = c.get("/static/watch.js").text
        shell = c.get("/static/shell.js").text
    assert "function h(tag, attrs, ...children)" in shell and "el.setAttribute(name," in shell
    for name in TABLE_FUNCTIONS:
        body = _function(setup, name)
        assert not re.search(r"\besc\(", body) and "innerHTML" not in body, name
    rows = watch[watch.index("function sheetLinks(f)"):watch.index("function rowCells(f)")]
    rows += watch[watch.index("function rowCells(f)"):watch.index("function rowCells(f)") + 1200]
    assert "innerHTML" not in rows and "escapeHtml" not in watch
