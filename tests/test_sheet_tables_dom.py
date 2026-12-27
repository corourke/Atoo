"""Build 04's sheet tables, as the browser draws them.

Busses, Mains and Matrix, Outputs and User signals and patches are built as
elements, so what they promise is checked on the page, not in the script's
text: each row a finding can jump to carries its id, kind and name and a
Findings cell for that id; its number chip comes first; its expand button
opens its own detail row; an editable sheet has a Remove row button on every
row; a bus's detail says where it feeds and how that is worked out; the
Outputs table folds a run of sockets under one row that opens it. The show is
the church desk's frozen capture (tests/fixtures), with a user slot added in
the test; nothing reads `examples/`.
"""

from __future__ import annotations

import json

from conftest import require_fastapi_testclient  # noqa: E402

require_fastapi_testclient()


def _church(tmp_path):
    from atoo import capture
    from atoo.snapshot import load_snapshot

    snap = __import__("pathlib").Path(__file__).parent / "fixtures" / "church-full-2026-10-24.snap"
    state = capture.state_from_snap(load_snapshot(str(snap)), "wing-full")
    result = capture.capture_desk(state, console_model="wing-full", made_from="snap",
                                  captured="2026-10-24", snapshot="captures/church.snap")
    directory = tmp_path / "church"
    capture.write_bundle(result, directory, evidence_name="church.snap", evidence=b"{}")
    (directory / "user.csv").write_text("slot,source,tap,leg,name\nUSR 1,CH 1,PRE,L+R,Talk feed\n")
    return directory


ROWS = """(id) => {
  const table = document.getElementById(id);
  const rows = [...table.querySelectorAll('tbody > tr.row-primary')];
  return rows.map((r) => ({
    id: r.id, kind: r.dataset.kind, name: r.dataset.name, step: r.dataset.step,
    first: r.cells[0].className, chip: !!r.cells[0].querySelector('.num-chip'),
    controls: (r.querySelector('.row-expand-btn') || {}).getAttribute
      ? r.querySelector('.row-expand-btn').getAttribute('aria-controls') : null,
    findings: (r.querySelector('td.col-findings') || { dataset: {} }).dataset.findingsFor || null,
    remove: !!r.querySelector('button[title="Remove row"][aria-label="Remove row"]'),
  }));
}"""


def test_in_chromium_the_sheet_tables_draw_what_they_promise(tmp_path, monkeypatch):
    from atoo.webui import create_app
    from test_webui_ui_followups import _Browser, _open_step, _serve

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    directory = _church(tmp_path)
    app = create_app(initial_bundle=str(directory),
                     initial_plan=json.loads((directory / "plan.json").read_text()),
                     initial_plan_path=str(directory / "plan.json"))
    url, server, thread = _serve(app)
    errors = []
    try:
        with _Browser() as b:
            page = b.page(url, 1440)
            page.on("pageerror", lambda e: errors.append(str(e)))
            _open_step(page, "plan")
            page.wait_for_selector("#plan-busses-table tbody tr")
            page.wait_for_selector("#plan-user-table tbody tr")
            busses = page.evaluate(ROWS, "plan-busses-table")
            mains = page.evaluate(ROWS, "plan-outputs-table")
            # A bus's detail, opened by its own button.
            feeds = page.evaluate("""() => {
              const row = document.querySelector('#plan-busses-table tbody tr.row-primary');
              row.querySelector('.row-expand-btn').click();
              const detail = document.getElementById(row.id + '-detail');
              const dt = [...detail.querySelectorAll('dt')].find((d) => d.textContent === 'Feeds');
              return [detail.hidden, dt ? dt.nextElementSibling.textContent : null,
                      detail.querySelectorAll('input[data-bus-col]').length];
            }""")
            sockets = page.evaluate("""() => {
              const t = document.getElementById('plan-sockets-table');
              const run = t.querySelector('tr.out-run');
              const toggle = run.querySelector('button[data-out-toggle]');
              const single = [...t.querySelectorAll('tr.out-row')];
              return {
                heads: [...t.querySelectorAll('thead th')].map((th) => th.className),
                run: [run.dataset.outRun === toggle.dataset.outToggle, toggle.getAttribute('aria-expanded'),
                      !!run.querySelector('.badge-ro.out-badge')],
                rows: single.map((r) => [r.dataset.outLabel,
                  (r.querySelector('td.col-findings') || { dataset: {} }).dataset.findingsFor,
                  !!r.querySelector('button[data-out-remove][title="Remove row"]'),
                  r.querySelector('.out-arrow').textContent]),
              };
            }""")
            user = page.evaluate("""() => {
              const row = document.querySelector('#plan-user-table tbody tr.user-row');
              return [row.dataset.userLabel, row.querySelector('.user-slot').textContent,
                      row.querySelector('.user-kind').textContent,
                      row.querySelector('input[data-user-col="source"]').value,
                      row.querySelector('select[data-user-col="tap"]').value,
                      !!row.querySelector('button[data-user-remove][title="Remove row"]')];
            }""")
    finally:
        server.should_exit = True
        thread.join(timeout=5)
    assert errors == []
    for rows, kind in ((busses, "bus"), (mains, "output")):
        assert rows, kind
        for r in rows:
            assert r["kind"] == kind and r["step"] == "plan" and r["id"].startswith(f"plan-{kind}-")
            assert r["first"] == "col-num" and r["chip"]
            assert r["controls"] == r["id"] + "-detail" and r["findings"] == r["id"]
            assert r["remove"], r["name"]
    assert feeds[0] is False
    assert feeds[1].endswith("worked out from the other rows' sources; edit those to change it")
    assert feeds[2] > 0
    assert sockets["heads"] == ["col-expand", "col-out-output", "col-out-source", "col-out-notes",
                                "col-remove", "col-findings"]
    assert sockets["run"] == [True, "false", True]
    for label, findings, remove, arrow in sockets["rows"]:
        assert findings == "plan-socket-" + label.lower().replace(" ", "-") and remove and arrow == "←"
    assert user == ["USR 1", "USR 1", "user signal", "CH 1", "PRE", True]
