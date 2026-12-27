"""Build Changes on Build's step 04, as the browser draws it (the
mockup approved, variant A).

The three compiles side by side, the rows saved, not built tagged in their
tables, the preview's four parts, Keep, and the refusal. The show is the
church desk's frozen capture with two choir mics and a choir wedge saved
onto it; the model is a scripted change set. Nothing reads `examples/`.
"""

from __future__ import annotations

import json

from conftest import require_fastapi_testclient  # noqa: E402

require_fastapi_testclient()

STATE = """() => {
  const text = (n) => (n ? n.textContent.replace(/\\s+/g, ' ').trim() : null);
  const box = document.getElementById('bc-preview');
  return {
    shown: !document.getElementById('sec-compile').hidden,
    cards: [...document.querySelectorAll('#sec-compile .compile h4')].map(text),
    lead: document.getElementById('bc-card').classList.contains('is-lead'),
    button: [text(document.getElementById('bc-btn')), document.getElementById('bc-btn').disabled],
    pending: document.getElementById('bc-pending').hidden ? null : text(document.getElementById('bc-pending')),
    unbuilt: [...document.querySelectorAll('#plan-render tr.row-unbuilt')].map((tr) =>
      [tr.id, text(tr.querySelector('.saved-tag'))]),
    preview: box.hidden ? null : {
      state: text(box.querySelector('.bc-head .state')),
      steps: [...box.querySelectorAll('.bc-step-head h4')].map(text),
      spill: [...(box.querySelectorAll('.bc-step')[2] || box).querySelectorAll('.bc-lines li')].map(text),
      refusal: text(box.querySelector('.bc-refusal')),
      buttons: [...box.querySelectorAll('button')].map(text),
      done: text(box.querySelector('.bc-done')),
    },
    run: text(document.getElementById('run-state')),
    runLabel: text(document.querySelector('#run-panel .run-label')),
  };
}"""


def _serve_show(tmp_path, monkeypatch, change_set):
    from test_build_changes import _plan, _saved_show
    from test_webui_ui_followups import _serve

    from atoo import build_changes, webui
    from atoo.ai_provider import FakeProvider

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    directory = _saved_show(tmp_path)
    monkeypatch.setattr(build_changes, "provider_factory",
                        lambda: FakeProvider(response=json.dumps(change_set)))
    app = webui.create_app(initial_bundle=str(directory), initial_plan=_plan(directory),
                           initial_plan_path=str(directory / "plan.json"))
    return directory, _serve(app)


def test_in_chromium_build_changes_previews_and_keeps_the_saved_rows(tmp_path, monkeypatch):
    from test_build_changes import _change_set, _plan
    from test_webui_ui_followups import _Browser, _open_step

    from atoo import build_changes

    directory, (url, server, thread) = _serve_show(tmp_path, monkeypatch, _change_set())
    errors = []
    try:
        with _Browser() as b:
            page = b.page(url, 1440)
            page.on("pageerror", lambda e: errors.append(str(e)))
            _open_step(page, "plan")
            page.wait_for_selector("#plan-render tr.row-unbuilt")
            before = page.evaluate(STATE)
            page.click("#bc-btn")
            page.wait_for_selector("#bc-preview:not([hidden]) [data-bc-keep]", timeout=20000)
            previewed = page.evaluate(STATE)
            page.click("[data-bc-keep]")
            page.wait_for_selector("#bc-preview [data-bc-apply]", timeout=10000)
            page.wait_for_function("() => !document.querySelector('#plan-render tr.row-unbuilt')")
            kept = page.evaluate(STATE)
    finally:
        server.should_exit = True
        thread.join(timeout=5)

    assert errors == []
    # Before: the three compiles, Build Changes leading with its count, and
    # each row saved, not built tinted and tagged in its table.
    assert before["shown"] and before["lead"]
    assert before["cards"] == ["Save No model", "Build Changes Model", "Rebuild Plan Model"]
    assert before["button"] == ["Build Changes3 rows", False]
    assert before["pending"].startswith("3 rows saved, not built input.csv CH 27 Choir 1, "
                                        "CH 39 Choir 2 · busses.csv BUS 7 Choir Wedge.")
    # The church capture's plan was read from the desk: it stays so.
    assert before["pending"].endswith("This plan was read from the desk: Build Changes keeps it so, "
                                      "and only these rows and what they spill into change. "
                                      "Rebuild Plan asks first.")
    assert before["unbuilt"] == [["plan-channel-choir-1", "Saved, not built"],
                                 ["plan-channel-choir-2", "Saved, not built"],
                                 ["plan-bus-choir-wedge", "Saved, not built"]]
    # The preview: four parts, the spillover named, nothing written yet.
    preview = previewed["preview"]
    assert preview["state"] == "Preview · writes nothing yet"
    assert preview["steps"] == ["From the sheets: 3 rows saved, not built",
                                "What your conventions add to them",
                                "Spillover: what changes outside those rows", "What it writes"]
    assert "BUS 3 VOCALS sources + Choir 1, Choir 2" in preview["spill"]
    assert preview["buttons"][-2:] == ["Keep in plan.json", "Cancel"]
    assert previewed["runLabel"] == "Build Changes" and previewed["run"] == "Done"
    assert previewed["button"][1] is True     # one preview at a time
    # Kept: written, the rows built, and the ways on.
    assert kept["preview"]["state"] == "Kept"
    assert kept["preview"]["done"].startswith("Built 3 rows into plan.json: busses.csv and "
                                              "plan.json written.")
    assert kept["preview"]["buttons"] == ["Back out", "Apply the difference →"]
    assert kept["unbuilt"] == [] and kept["button"] == ["Build Changesnothing to build", True]
    assert build_changes.saved_rows(_plan(directory)) == []


def test_in_chromium_a_refused_build_changes_says_why_and_writes_nothing(tmp_path, monkeypatch):
    from test_build_changes import _change_set, _modify
    from test_webui_ui_followups import _Browser, _open_step

    change_set = _change_set()
    change_set["modify"].append(_modify("dca", "Vocals", {"index": 12}))
    directory, (url, server, thread) = _serve_show(tmp_path, monkeypatch, change_set)
    plan_before = (directory / "plan.json").read_text()
    errors = []
    try:
        with _Browser() as b:
            page = b.page(url, 1440)
            page.on("pageerror", lambda e: errors.append(str(e)))
            _open_step(page, "plan")
            page.wait_for_selector("#plan-render tr.row-unbuilt")
            page.click("#bc-btn")
            page.wait_for_selector("#bc-preview:not([hidden]) .bc-refusal", timeout=20000)
            refused = page.evaluate(STATE)
            page.click("[data-bc-close]")
            closed = page.evaluate(STATE)
    finally:
        server.should_exit = True
        thread.join(timeout=5)

    assert errors == []
    preview = refused["preview"]
    assert preview["state"] == "Refused · nothing written"
    assert preview["refusal"].startswith("Refused: nothing is written. The conventions would move "
                                         "'Vocals' from DCA 1 to DCA 12")
    assert preview["refusal"].endswith("To change it as the conventions say: Rebuild Plan.")
    assert preview["buttons"] == ["Close"] and preview["steps"][-1].startswith("Spillover")
    assert refused["run"] == "Refused"
    assert closed["preview"] is None and len(closed["unbuilt"]) == 3
    assert (directory / "plan.json").read_text() == plan_before
