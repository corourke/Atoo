"""Build 04's Channels table, as the browser draws it.

The table is built as elements, so what it promises is checked on the page
rather than in the script's text: the header; the desk number first in every
row; a stereo channel's ST and its partner row; a blank cell's placeholder,
which is the plan's value; the plan's name for the strip under the input's
own; 48V as the input list's tick; a row the plan does not place, and one the
list skips; a Findings cell per channel; and the fold-open detail -- preset,
notes, the alternate input. The show is a copy of the packaged Demo, edited
in the test; nothing reads `examples/`.
"""

from __future__ import annotations

import json
import re
import shutil

from conftest import require_fastapi_testclient  # noqa: E402

require_fastapi_testclient()


def _show(tmp_path):
    from atoo import webui

    directory = tmp_path / "show"
    shutil.copytree(webui.DEMO_SHOW_DIR, directory)
    plan = json.loads((directory / "plan.json").read_text())
    kick = next(c for c in plan["channels"] if c["name"] == "Kick")
    kick["name"] = "Kick In"                       # the strip's name, not the input's
    snare = next(c for c in plan["channels"] if c["name"] == "Snare")
    snare["alt_patch"] = {"group": "LCL", "sockets": [7], "stated": True}
    (directory / "plan.json").write_text(json.dumps(plan))
    lines = (directory / "input.csv").read_text().splitlines()
    header = lines[0].split(",")
    lines = [line if not line.split(",")[header.index("name")] == "Kick"
             else line.replace("AES50-A 1", "", 1) for line in lines]   # Kick's patch left blank
    blank = {c: "" for c in header}
    lines.append(",".join({**blank, "order": "-", "name": "Spare", "category": "misc", "type": "Mic",
                           "phantom": "FALSE"}[c] for c in header))
    lines.append(",".join({**blank, "name": "Hi Hat", "category": "drums", "type": "Mic",
                           "phantom": "FALSE"}[c] for c in header))
    (directory / "input.csv").write_text("\n".join(lines) + "\n")
    return directory


DRAWN = """() => {
  const table = document.getElementById('plan-channels-table');
  const rows = [...table.querySelectorAll('tbody > tr.row-primary')];
  const byName = (n) => rows.find((r) => r.dataset.name === n);
  const inputRow = (n) => rows.find((r) => [...r.querySelectorAll('input[data-input-col="name"]')]
    .some((i) => i.value === n));
  const text = (el) => el ? el.textContent.trim() : null;
  const oh = byName('OH');
  const pair = oh.nextElementSibling.classList.contains('row-detail')
    ? oh.nextElementSibling.nextElementSibling : oh.nextElementSibling;
  const kick = byName('Kick In');
  const patch = kick.querySelector('input[data-input-col="patch"]');
  return {
    editable: table.dataset.editable,
    heads: [...table.querySelectorAll('thead th')].map((th) => th.className.split(' ')[0]),
    firstCells: rows.map((r) => r.cells[0].className),
    channelChips: rows.filter((r) => r.dataset.kind === 'channel')
      .every((r) => r.cells[0].querySelector('.num-chip')),
    painted: [...table.querySelectorAll('.num-chip[data-colour]')].map((c) => [c.dataset.colour, c.title]),
    ohBadge: text(oh.querySelector('.prop.ct-st')),
    pairOf: pair.dataset.pairOf, ohId: oh.id,
    pairBadge: text(pair.querySelector('.prop.ct-st')),
    pairChipSub: !!pair.querySelector('.num-chip.num-chip-sub'),
    placeholder: patch.placeholder, placeholderTitle: patch.title,
    deskName: text(kick.querySelector('.ct-desk-name')),
    kickPhantom: kick.querySelector('input[data-input-col="phantom"]').checked,
    findings: rows.filter((r) => r.dataset.kind === 'channel')
      .every((r) => r.querySelector('td.col-findings').dataset.findingsFor === r.id),
    hiHat: inputRow('Hi Hat') && [inputRow('Hi Hat').className, text(inputRow('Hi Hat').querySelector('.ct-unplanned-note'))],
    spare: inputRow('Spare') && [inputRow('Spare').className, text(inputRow('Spare').querySelector('.ct-unassigned'))],
  };
}"""

DETAIL = """(name) => {
  const row = [...document.querySelectorAll('#plan-channels-table tr.row-primary')]
    .find((r) => r.dataset.name === name);
  row.querySelector('.row-expand-btn').click();
  const detail = document.getElementById(row.id + '-detail');
  const kv = {};
  detail.querySelectorAll('dt').forEach((dt) => { kv[dt.textContent] = dt.nextElementSibling; });
  const note = kv.Notes && kv.Notes.querySelector('button.note-btn');
  return {
    hidden: detail.hidden,
    preset: kv.Preset ? kv.Preset.textContent : null,
    alternate: kv.Alternate ? kv.Alternate.textContent : null,
    writtenTo: kv['Written to'] ? kv['Written to'].querySelectorAll('code').length : 0,
    note: note ? [note.className, note.title, !!note.querySelector('svg')] : null,
    provenance: !!detail.querySelector('details.setup-provenance summary'),
  };
}"""


def test_in_chromium_the_channels_table_draws_what_it_promises(tmp_path, monkeypatch):
    from atoo.webui import create_app
    from test_webui_ui_followups import _Browser, _open_step, _serve

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    directory = _show(tmp_path)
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
            page.wait_for_selector("#plan-channels-table tbody tr")
            drawn = page.evaluate(DRAWN)
            kick = page.evaluate(DETAIL, "Kick In")
            snare = page.evaluate(DETAIL, "Snare")
    finally:
        server.should_exit = True
        thread.join(timeout=5)
    assert errors == []
    assert drawn["editable"] == "1"
    assert drawn["heads"][:2] == ["col-num", "col-expand"] and drawn["heads"][-2:] == ["col-remove", "col-findings"]
    assert set(drawn["firstCells"]) == {"col-num"} and drawn["channelChips"]
    # A chip is painted by the color's own name, and its title says it.
    assert drawn["painted"]
    for colour, title in drawn["painted"]:
        assert re.fullmatch(r"Color: \S.* \(col \d+\)( — the second socket of this stereo pair)?", title)
        assert title.split(" (col")[0][len("Color: "):].lower() == colour
    assert drawn["ohBadge"] == "ST" and drawn["pairOf"] == drawn["ohId"]
    assert drawn["pairBadge"] == "↳ ST" and drawn["pairChipSub"]
    assert drawn["placeholder"] == "AES50-A 1"
    assert drawn["placeholderTitle"] == "Blank in the input list; the plan has AES50-A 1"
    assert drawn["deskName"] == "on desk: Kick In" and drawn["kickPhantom"] is True
    assert drawn["findings"]
    assert "row-unplanned" in drawn["hiHat"][0] and drawn["hiHat"][1] == "not in this plan"
    assert "row-skipped" in drawn["spare"][0] and drawn["spare"][1] == "skipped"
    assert kick["hidden"] is False and kick["preset"].startswith("Kick In (") and "values)" in kick["preset"]
    assert kick["note"][0] == "btn-icon note-btn has-note ct-note-detail" and kick["note"][2]
    assert kick["writtenTo"] >= 1
    assert snare["alternate"] == "LCL 7"
