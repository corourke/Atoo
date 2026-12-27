"""Build 04's output and blocks, as the browser draws them.

The Build output (its source and verify lines, the Details fold with the
notes and the build log, what changed since the last build) and each
table's block head and box are built as elements, so what they promise is
checked on the page, not in the script's text: the changes list names each
strip and links it to its row, says which were not asked for and opens for
them; the Details fold carries the notes and the log; the help pop-up opens
from its own button; a bus sheet's Save shows only once there is something
to save. The show is the church desk's frozen capture (tests/fixtures),
with the rest laid on in the test; nothing reads `examples/`.
"""

from __future__ import annotations

import json

from conftest import require_fastapi_testclient  # noqa: E402

require_fastapi_testclient()


def _rich(tmp_path):
    """The church capture, plus what a capture has none of: notes from each
    author, a build log, and what changed since the last build (asked for
    and not)."""
    from test_sheet_tables_dom import _church

    directory = _church(tmp_path)
    with (directory / "user.csv").open("a") as f:
        f.write("USR 2,CH 2,PRE,L+R,Second feed\n")
    plan = json.loads((directory / "plan.json").read_text())
    plan["notes"] = list(plan.get("notes") or []) + [
        {"text": "Kept the desk's own color for the drums.", "source": "capture"},
        {"text": "A trailing comma in the reply was read as the end of the list.", "source": "repair"}]
    plan["meta"]["build_log"] = {
        "generator": {"notes": [{"t": 1.5, "text": "Laying out the drums first."}],
                      "usage": {"input": 41771, "output": 6020, "cost": 1.234, "model": "claude-test"}}}
    first = plan["channels"][0]
    plan["meta"]["changes_since_previous"] = {
        "against": "plan.previous.json", "counts": {"changed": 1, "added": 1, "unasked": 1},
        "strips": [{"collection": "channels", "kind": "changed", "label": f"CH 1 {first['name']}",
                    "slot": [first.get("bank", "ch"), first["channel"]], "severity": "WARNING",
                    "summary": "HPF 80 Hz -> 100 Hz"},
                   {"collection": "busses", "kind": "added", "label": "BUS 9 Brass",
                    "severity": "INFO", "summary": "added", "reason": "the input list gained the brass"}],
        "notes": ["the conventions are the ones the last build read"]}
    (directory / "plan.json").write_text(json.dumps(plan))
    return directory, plan


PAGE = """() => {
  const text = (n) => (n ? n.textContent.replace(/\\s+/g, ' ').trim() : null);
  const box = document.getElementById('sec-changes');
  const items = [...box.querySelectorAll('ul.chg-list > li')].map((li) => ({
    sev: text(li.querySelector('.sev')),
    link: li.querySelector('a.chg-link') ? li.querySelector('a.chg-link').dataset.row : null,
    rowThere: !!(li.querySelector('a.chg-link')
                 && document.getElementById(li.querySelector('a.chg-link').dataset.row)),
    text: text(li)}));
  const details = document.getElementById('plan-notes-details');
  const channels = document.getElementById('plan-channels-block');
  const help = document.querySelector('button.help-btn[aria-controls="help-plan-table"]');
  return {
    changes: {open: box.open, head: text(box.querySelector('summary > h3')),
              unasked: text(box.querySelector('summary .sev-warning')),
              aside: text(box.querySelector('summary .push')), items,
              basis: [...box.querySelectorAll('p.chg-basis')].map(text)},
    details: details && {summary: text(details.querySelector('summary')), text: text(details)},
    heads: [...document.querySelectorAll('#plan-render .block-head h2')].map(text),
    channels: channels && {cls: channels.className,
                           slot: !!channels.querySelector('#plan-input-toolbar-slot'),
                           table: !!channels.querySelector('#plan-channels-table')},
    summary: !!document.getElementById('plan-findings-summary'),
    adds: ['data-bus-add', 'data-out-add', 'data-user-add'].map((attr) => {
      const b = document.querySelector(`[${attr}]`);
      const row = b && b.closest('.sheet-add');
      return b && [row.parentElement.id, row.parentElement.lastElementChild === row, text(b)];
    }),
    help: help && {expanded: help.getAttribute('aria-expanded'),
                   hidden: document.getElementById('help-plan-table').hidden,
                   text: text(document.getElementById('help-plan-table'))},
    badges: [...document.querySelectorAll('#plan-render button.fbadge')].map((b) => ({
      sev: b.dataset.sev, cls: b.className, letter: b.firstChild.textContent})),
    stray: /\\[object |undefined|null/.test(document.getElementById('panel-plan').innerText),
  };
}"""


def test_in_chromium_the_build_output_and_its_blocks_draw_what_they_promise(tmp_path, monkeypatch):
    from atoo.webui import create_app
    from test_webui_ui_followups import _Browser, _open_step, _serve

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    directory, plan = _rich(tmp_path)
    app = create_app(initial_bundle=str(directory), initial_plan=plan,
                     initial_plan_path=str(directory / "plan.json"))
    url, server, thread = _serve(app)
    errors = []
    try:
        with _Browser() as b:
            page = b.page(url, 1440)
            page.on("pageerror", lambda e: errors.append(str(e)))
            _open_step(page, "plan")
            page.wait_for_selector("#plan-busses-table tbody tr")
            page.wait_for_timeout(300)
            got = page.evaluate(PAGE)
            # The help pop-up opens from its own button (shell.js's handler).
            opened = page.evaluate("""() => {
              const button = document.querySelector('button[aria-controls="help-plan-table"]');
              button.click();
              return [button.isConnected, button.getAttribute('aria-expanded'),
                      document.getElementById('help-plan-table').hidden];
            }""")
            page.keyboard.press("Escape")
            # The bus sheet's Save is hidden until there is something to
            # save; adding a bus is something.
            save = page.evaluate("""() => {
              const before = document.querySelector('[data-bus-save]').hidden;
              document.querySelector('[data-bus-add]').click();
              return [before, document.querySelector('[data-bus-save]').hidden];
            }""")
            ladder = page.evaluate("window.Atoo.severities.names")
    finally:
        server.should_exit = True
        thread.join(timeout=5)

    assert errors == []
    assert not got["stray"], "a node, undefined or null was drawn as text"
    # What changed since the last build: open, since one was not asked for.
    changes = got["changes"]
    assert changes["open"] is True
    assert changes["head"] == "Changed since the last build"
    assert changes["unasked"] == "1 not asked for"
    assert changes["aside"] == "2 strips: 1 added, 1 changed"
    warning, info = changes["items"]
    assert warning["sev"] == "Warning" and warning["link"] and warning["rowThere"]
    assert "HPF 80 Hz" in warning["text"] and "the model rewrote it" in warning["text"]
    assert info["sev"] == "Info" and info["link"] is None
    assert info["text"].endswith("BUS 9 Brass: added -- the input list gained the brass")
    assert changes["basis"] == ["The conventions are the ones the last build read."]
    # The notes and the build log under one folded Details line.
    assert got["details"]["summary"].startswith("Details")
    # A repair note is folded there with the rest.
    for words in ("Kept the desk's own color for the drums.",
                  "A trailing comma in the reply was read as the end of the list.",
                  "Laying out the drums first."):
        assert words in got["details"]["text"], words
    # Each table is a block: its head, then its box.
    assert got["heads"][:3] == ["Channels", "Busses", "Mains and Matrix"]
    assert "User signals and patches" in got["heads"] and "Outputs" in got["heads"]
    assert got["channels"] == {"cls": "panel box plan-table-section", "slot": True, "table": True}
    assert got["summary"]
    # Each Add button sits under its own table, last in its box.
    assert got["adds"] == [["plan-busses-block", True, "Add a bus"],
                           ["plan-sockets-block", True, "Add a socket"],
                           ["plan-user-block", True, "Add a slot"]]
    # The help pop-up: closed, labelled, and opened by its button.
    assert got["help"]["expanded"] == "false" and got["help"]["hidden"] is True
    assert got["help"]["text"].startswith("Ch is the channel the plan puts the input on, in the color it sets.")
    assert opened == [True, "true", False]
    assert save == [True, False]
    # A badge per severity found, lettered by the server's ladder.
    assert got["badges"], "sanity: the church plan has findings"
    for badge in got["badges"]:
        assert badge["sev"] in ladder and badge["cls"] == f"fbadge fbadge-{badge['sev']}"
        assert badge["letter"] == badge["sev"][0].upper()


HOLD_SAVES = """() => {
  // Each sheet Save waits in the page until the test lets it go.
  const real = window.fetch.bind(window);
  window.__saves = 0;
  window.__release = null;
  window.fetch = (url, opts) => {
    if (!/\\/api\\/build\\/([a-z-]+-sheet|input-list)\\/save$/.test(String(url))) return real(url, opts);
    window.__saves += 1;
    return new Promise((resolve) => { window.__release = () => resolve(real(url, opts)); });
  };
}"""

TYPE = """([selector, value]) => {
  const input = document.querySelector(selector);
  input.focus();
  input.value = value;
  input.dispatchEvent(new Event('input', { bubbles: true }));
}"""


def _cells(page, table, attr):
    """The Name cells of a sheet table's first two rows, as selectors that
    find them again after a redraw."""
    return page.evaluate("""([table, attr]) => {
      const row = attr.replace('-col', '-row');
      return [...document.querySelectorAll(`#${table} input[${attr}="name"]`)].slice(0, 2)
        .map((i) => `#${table} input[${row}="${CSS.escape(i.getAttribute(row))}"][${attr}="${i.getAttribute(attr)}"]`);
    }""", [table, attr])


def test_in_chromium_a_sheet_save_goes_once_and_keeps_what_is_typed_meanwhile(tmp_path, monkeypatch):
    """Audit L128: a double-click on a sheet's Save sent two requests, the
    second refused, and what was typed while the first was out was lost.
    Save is disabled while its request is out, and an edit made meanwhile
    is on the page afterwards, still unsaved, with Save lit again."""
    from atoo.webui import create_app
    from test_webui_ui_followups import _Browser, _open_step, _serve

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    directory, plan = _rich(tmp_path)
    app = create_app(initial_bundle=str(directory), initial_plan=plan,
                     initial_plan_path=str(directory / "plan.json"))
    url, server, thread = _serve(app)
    errors, results = [], {}
    try:
        with _Browser() as b:
            page = b.page(url, 1440)
            page.on("pageerror", lambda e: errors.append(str(e)))
            _open_step(page, "plan")
            page.wait_for_selector("#plan-busses-table tbody tr")
            page.wait_for_selector("#plan-user-table tbody tr")
            page.evaluate(HOLD_SAVES)
            for sheet, table, attr, save, file in (
                    ("bus", "plan-busses-table", "data-bus-col", "[data-bus-save]", "busses.csv"),
                    ("user", "plan-user-table", "data-user-col", "[data-user-save]", "user.csv")):
                first, second = _cells(page, table, attr)
                saves = page.evaluate("window.__saves")
                page.evaluate(TYPE, [first, "Saved Once"])
                page.dblclick(save)
                page.wait_for_function("() => window.__release")
                held = page.evaluate(f"document.querySelector('{save}').disabled")
                page.evaluate(TYPE, [second, "Typed Meanwhile"])
                page.evaluate("() => { const go = window.__release; window.__release = null; go(); }")
                page.wait_for_function(f"() => !document.querySelector('{save}').disabled")
                page.wait_for_timeout(300)
                on_disk = (directory / file).read_text()
                after = page.evaluate("""([second, save]) => {
                  const cell = document.querySelector(second), button = document.querySelector(save);
                  return [cell.value, cell.classList.contains('is-edited'), button.hidden, button.disabled];
                }""", [second, save])
                results[sheet] = {"requests": page.evaluate("window.__saves") - saves, "held": held,
                                  "first": "Saved Once" in on_disk, "second": "Typed Meanwhile" in on_disk,
                                  "after": after, "note": page.evaluate("document.getElementById('plan-render').innerText")}
                # The next Save writes what was typed meanwhile.
                page.click(save)
                page.wait_for_function("() => window.__release")
                page.evaluate("() => { const go = window.__release; window.__release = null; go(); }")
                page.wait_for_function(f"() => {{ const b = document.querySelector('{save}'); return !b || b.hidden; }}")
                results[sheet]["later"] = "Typed Meanwhile" in (directory / file).read_text()
            # The Channels table's Save (the input list's, Build 04's copy of
            # step 02's button): disabled while its request is out too.
            saves = page.evaluate("window.__saves")
            page.evaluate(TYPE, ['#plan-channels-table input[data-input-col="name"]', "Saved Channel"])
            page.wait_for_function("() => { const b = document.getElementById('plan-input-save-btn');"
                                   " return b && !b.hidden && !b.disabled; }")
            page.dblclick("#plan-input-save-btn")
            page.wait_for_function("() => window.__release")
            held = page.evaluate("document.getElementById('plan-input-save-btn').disabled")
            page.evaluate("() => { const go = window.__release; window.__release = null; go(); }")
            page.wait_for_function("() => document.getElementById('plan-input-save-btn').hidden")
            results["channels"] = {"requests": page.evaluate("window.__saves") - saves, "held": held,
                                   "saved": "Saved Channel" in (directory / "input.csv").read_text()}
    finally:
        server.should_exit = True
        thread.join(timeout=5)

    assert errors == []
    assert results.pop("channels") == {"requests": 1, "held": True, "saved": True}
    for sheet, got in results.items():
        assert got["requests"] == 1, sheet
        assert got["held"] is True, sheet
        assert got["first"] and not got["second"], sheet
        assert got["after"] == ["Typed Meanwhile", True, False, False], sheet
        assert "What you typed since is not saved yet." in got["note"], sheet
        assert got["later"], sheet
