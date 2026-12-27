"""Keeping a change in the show (`atoo patch --promote`, the page's "Keep this in the show"): plan.json and each sheet the change touches come to say what it did, removals
included, through the sheets' own splice and overlay, verified as a Save is. instructions.md is
never written; a field no sheet holds is kept in plan.json and said at INFO.

The CLI tests write a change first with a canned change set against the fake desk (`test_patch`'s
fixtures); the engine tests build both plans in the test (`test_amend.applied_plan`, the change
merged by `patch.plan_patch`) and write the sheets from the first. Nothing reads a bundle under
`examples/`.
"""

from __future__ import annotations

import csv
import io
import json

import pytest

from atoo import (cli, input_list, journal_stack, outputs_sheet, patch, promote, sheets,
                  source_edit)
from test_amend import applied_plan, occupancy
from test_patch import HORNS_TEXT, _bundle, _patch, _reply, desk, model  # noqa: F401
from test_patch_remove_outputs import _matrix_without_a, _mon_without_a
from test_patch_remove_outputs import _plan as _plan_with_aes50

INPUTS = (
    "patch,name,category,type,model,phantom,notes\n"
    "A 1,Kick,drums,Mic,Beta91A,TRUE,\n"
    "A 18,T.Sax SM57,horns,Mic,SM57,FALSE,\n"
    "A 9,F VOX 1,vocals,Mic,,FALSE,\n"
)
INSTRUCTIONS = "# Tonight's show\n\nKeep the horns dry.\n"


@pytest.fixture
def show(tmp_path):
    show = _bundle(tmp_path)
    (show / "input.csv").write_text(INPUTS)
    (show / "instructions.md").write_text(INSTRUCTIONS)
    return show


def _promote(show, ref, *extra):
    return cli.main(["patch", "--show", str(show), "--promote", ref, *extra])


def _channels(show) -> dict:
    plan = json.loads((show / "plan.json").read_text())
    return {f"{c.get('bank') or 'ch'}:{c['channel']}": c for c in plan["channels"]}


# ---- a change written to a desk, kept from the command line -----------------------------------

def test_a_preview_shows_what_would_be_kept_file_by_file_and_writes_nothing(show, desk, model,
                                                                           capsys):
    assert _patch(show, confirm=True) == 0, capsys.readouterr()
    plan_before = (show / "plan.json").read_bytes()
    capsys.readouterr()
    assert _promote(show, "1") == 0
    out = capsys.readouterr().out
    assert "Keep change 1: Horns for tonight in the show:" in out
    assert "  input.csv:\n    row 'Trumpet' added, on channel 21 from AES50-A 21" in out
    assert "  plan.json:\n" in out and "instructions.md is not touched" in out
    assert "Nothing was written -- this was a preview" in out
    assert (show / "input.csv").read_text() == INPUTS
    assert (show / "instructions.md").read_text() == INSTRUCTIONS
    assert (show / "plan.json").read_bytes() == plan_before


def test_confirm_puts_the_added_inputs_into_the_list_and_the_plan(show, desk, model, capsys):
    assert _patch(show, confirm=True) == 0, capsys.readouterr()
    assert _promote(show, "Horns for tonight", "--confirm") == 0, capsys.readouterr()
    out = capsys.readouterr().out
    assert "Written: input.csv, plan.json" in out

    csv_text = (show / "input.csv").read_text()
    rows = input_list.parse_input_list(csv_text)
    added = {r.name: r for r in rows[3:]}
    assert set(added) == {"Trumpet", "Trombone", "T.Sax"}
    # On the strip the change put it on, from the socket it is on -- where the cable is.
    assert added["Trumpet"].patch == "AES50-A 21" and added["Trumpet"].channel == ("ch", 21)
    # Category: that of the input already on the list sharing its DCA.
    assert added["Trumpet"].category == "horns"
    assert any("shares its DCA 'Horns'" in line for line in out.splitlines())
    # The rows already there keep their text.
    assert [r.name for r in rows[:3]] == ["Kick", "T.Sax SM57", "F VOX 1"]

    channels = _channels(show)
    assert channels["ch:21"]["name"] == "Trumpet"
    assert channels["ch:21"]["patch"]["sockets"] == [21]
    assert (show / "instructions.md").read_text() == INSTRUCTIONS


def test_keeping_twice_writes_nothing_the_second_time(show, desk, model, capsys):
    assert _patch(show, confirm=True) == 0, capsys.readouterr()
    assert _promote(show, "change 1", "--confirm") == 0
    once = ((show / "input.csv").read_text(), (show / "plan.json").read_text())
    capsys.readouterr()
    assert _promote(show, "1", "--confirm") == 0
    assert "already in the show" in capsys.readouterr().out
    assert ((show / "input.csv").read_text(), (show / "plan.json").read_text()) == once


def test_a_kept_change_is_not_one_a_full_apply_warns_it_replaces(show, desk, model, capsys):
    assert _patch(show, confirm=True) == 0, capsys.readouterr()
    found = journal_stack.replaced_changes_diagnostic(show, None)
    assert found is not None and "change 1: Horns for tonight" in found.message
    assert _promote(show, "1", "--confirm") == 0
    assert journal_stack.replaced_changes_diagnostic(show, None) is None


def test_the_journal_records_the_plan_the_change_was_made_from(show, desk, model, capsys):
    assert _patch(show, confirm=True) == 0, capsys.readouterr()
    [entry] = journal_stack.entries(show)
    payload = json.loads(entry.path.read_text())
    base = payload[promote.BASE_PLAN_BLOCK]["plan"]
    assert [c["channel"] for c in base["channels"]] == list(range(1, 20))


def test_an_undone_change_is_refused(show, desk, model, capsys):
    assert _patch(show, confirm=True) == 0, capsys.readouterr()
    assert cli.main(["undo", "--show", str(show), "--console", "198.51.100.9", "--confirm"]) == 0
    capsys.readouterr()
    assert _promote(show, "1", "--confirm") == 1
    err = capsys.readouterr().err
    assert "was undone" in err and "nothing of it to keep" in err
    assert (show / "input.csv").read_text() == INPUTS


def test_crlf_line_ends_are_kept(show, desk, model, capsys):
    (show / "input.csv").write_bytes(INPUTS.replace("\n", "\r\n").encode())
    assert _patch(show, confirm=True) == 0, capsys.readouterr()
    assert _promote(show, "1", "--confirm") == 0, capsys.readouterr()
    raw = (show / "input.csv").read_bytes().decode()
    assert "\n" not in raw.replace("\r\n", "") and raw.endswith("\r\n")


def test_an_input_already_on_the_list_gets_no_second_row(show, desk, model, capsys):
    (show / "input.csv").write_text(INPUTS + "A 21,Trumpet,horns,Mic,,FALSE,\n")
    assert _patch(show, confirm=True) == 0, capsys.readouterr()
    assert _promote(show, "1", "--confirm") == 0
    rows = input_list.parse_input_list((show / "input.csv").read_text())
    trumpet = [r for r in rows if r.name == "Trumpet"]
    assert len(trumpet) == 1 and trumpet[0].channel == ("ch", 21)


def test_a_change_no_sheet_holds_is_kept_in_the_plan_and_said(show, desk, model, capsys):
    change_set = patch.empty_change_set("Vocal HPF")
    change_set["modify"] = [{"object": "channel", "name": "F VOX 1", "change": "HPF 100",
                             "fields": {"processing.hpf_hz": 100}}]
    model.response = _reply(change_set)
    assert _patch(show, confirm=True) == 0, capsys.readouterr()
    capsys.readouterr()
    assert _promote(show, "vocal hpf", "--confirm") == 0
    out = capsys.readouterr().out
    assert "channel 'F VOX 1' (ch:13): processing (in plan.json only)" in out
    assert "NOTE 1 field(s) the change set are held by no sheet" in out
    assert (show / "input.csv").read_text() == INPUTS
    assert _channels(show)["ch:13"]["processing"]["hpf_hz"] == 100
    assert (show / "instructions.md").read_text() == INSTRUCTIONS


def test_the_changes_are_listed_when_the_reference_matches_none(show, desk, model, capsys):
    assert _patch(show, confirm=True) == 0, capsys.readouterr()
    capsys.readouterr()
    assert _promote(show, "bagpipes") == 1
    err = capsys.readouterr().err
    assert "no change 'bagpipes'" in err and "change 1: Horns for tonight" in err


def test_usage(show, desk, model, capsys):
    assert cli.main(["patch", "--promote", "1"]) == 1
    assert "--promote needs --show" in capsys.readouterr().err
    assert cli.main(["patch", "--show", str(show), "horns", "--promote", "1"]) == 1
    assert "--promote keeps a change already written, so it takes no change text" in \
        capsys.readouterr().err


def test_a_stereo_channel_is_two_rows(show, desk, model, capsys):
    change_set = patch.empty_change_set("Playback")
    from test_amend import horn
    playback = horn(20, "Playback", 21)
    playback["source"] = {"input": "Playback", "type": "Line", "model": None,
                          "stereo": True, "phantom": False}
    playback["patch"] = {"group": "A", "sockets": [21, 22], "stated": True}
    change_set["add"]["channels"] = [playback]
    model.response = _reply(change_set)
    assert _patch(show, confirm=True) == 0, capsys.readouterr()
    assert _promote(show, "1", "--confirm") == 0, capsys.readouterr()
    rows = input_list.parse_input_list((show / "input.csv").read_text())
    assert [(r.name, r.patch, r.type) for r in rows[3:]] == [
        ("Playback L", "AES50-A 21", "Line"), ("Playback R", "AES50-A 22", "Line")]


# ---- the engine, on plans built here ----------------------------------------------------------

def _input_text(plan: dict) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["channel", "patch", "name", "category", "type", "model", "phantom", "dca",
                     "mute_group", "notes"])
    for channel in plan["channels"]:
        found = channel.get("patch") or {}
        sockets = found.get("sockets") or []
        writer.writerow([channel["channel"],
                         input_list.format_socket(found["group"], sockets[0]) if sockets else "OFF",
                         (channel.get("source") or {}).get("input") or channel["name"], "other",
                         "Mic", "", "FALSE", ";".join(channel.get("dca") or []),
                         ";".join(channel.get("mute_group") or []), "a note"])
    return out.getvalue()


def _sheeted(tmp_path, plan: dict):
    """A show whose plan.json is `plan` and whose sheets say it."""
    directory = tmp_path / "sheeted"
    directory.mkdir()
    (directory / "plan.json").write_text(json.dumps(plan, indent=2))
    (directory / "input.csv").write_text(_input_text(plan))
    rows = [{c: r.get(c, "") for c in sheets.BUS_COLUMNS} for r in sheets.bus_rows_from_plan(plan)]
    text, _ = source_edit.splice_bus_sheet(None, [{"line": None, "values": r} for r in rows])
    (directory / "busses.csv").write_text(text)
    (directory / "outputs.csv").write_text(
        outputs_sheet.csv_text(outputs_sheet.rows_from_plan(plan)))
    return directory


def _changed(before: dict, change_set: dict, text: str) -> dict:
    amendment, _merge = patch.plan_patch(before, patch.validate_change_set(change_set), occupancy(),
                                         console_model="wing-compact", text=text)
    assert not amendment.blocked, [c.line() for c in amendment.blocked]
    return amendment.effective_plan


def test_sockets_taken_off_leave_the_outputs_sheet_and_the_bus_sheet_says_what_is_left(tmp_path):
    before = _plan_with_aes50()
    change_set = patch.empty_change_set("AES50-A off")
    change_set["modify"] = [_matrix_without_a(), _mon_without_a()]
    after = _changed(before, change_set, "Remove the AES50-A outputs")
    show = _sheeted(tmp_path, before)
    kept = promote.keeping(show, before, after, "change 1: AES50-A off")
    assert set(kept.sheets) == {"busses.csv", "outputs.csv"} and not kept.plan_only
    promote.write(show, kept)

    outputs = [r["output"] for r in outputs_sheet.read_rows((show / "outputs.csv").read_text())]
    assert not [o for o in outputs if o.startswith("AES50-A")] and "LCL 7" in outputs
    bus_rows = {r.values["bus"]: r.values
                for r in source_edit.read_records((show / "busses.csv").read_text())[1]}
    assert bus_rows["Bus 1"]["outputs"] == "LCL 1"
    assert bus_rows["Matrix 1"]["outputs"] == "LCL 7-8"
    plan = json.loads((show / "plan.json").read_text())
    assert plan["outputs"]["Matrix 1"]["patches"] == [{"group": "LCL", "sockets": [7, 8]}]
    # Nothing left to write: kept already.
    assert promote.keeping(show, before, after, "change 1").already


def test_a_dropped_channel_loses_its_row_and_an_unpatched_one_reads_off(tmp_path):
    before = applied_plan()
    change_set = patch.empty_change_set("drop and unpatch")
    change_set["drop"]["channels"] = ["MLD VOX"]
    change_set["modify"] = [{"object": "channel", "name": "Keys", "change": "unpatched",
                             "fields": {"patch": None}}]
    after = _changed(before, change_set, "drop MLD VOX and unpatch Keys")
    show = _sheeted(tmp_path, before)
    promote.write(show, promote.keeping(show, before, after, "change 2"))
    rows = {r.name: r for r in input_list.parse_input_list((show / "input.csv").read_text())}
    assert "MLD VOX" not in rows
    assert rows["Keys L"].unpatched
    assert rows["Kick"].notes == "a note"            # an untouched row keeps every cell
    names = [c["name"] for c in json.loads((show / "plan.json").read_text())["channels"]]
    assert "MLD VOX" not in names
    # The bus sheet's sources no longer name the dropped channel.
    assert "MLD VOX" not in (show / "busses.csv").read_text()


def test_an_insert_moves_rows_to_their_new_strips_and_renames_none(tmp_path):
    """An insert renumbers the strips after it: each input's row says its new strip, and no
    row is taken for another input's just because it now holds that strip's number."""
    from test_patch_insert import INSERT, _review

    before = applied_plan()
    amendment, _merge = _review(INSERT)
    assert not amendment.blocked
    show = _sheeted(tmp_path, before)
    kept = promote.keeping(show, before, amendment.effective_plan, "change 4: Add HiHat")
    promote.write(show, kept)
    rows = {r.name: r for r in input_list.parse_input_list((show / "input.csv").read_text())}
    assert rows["HiHat"].channel == ("ch", 3)
    assert rows["HH"].channel == ("ch", 4) and rows["Tom1"].channel == ("ch", 5)
    assert {(c.get("source") or {}).get("input") or c["name"] for c in before["channels"]} \
        <= set(rows)
    assert not [line for line in kept.plan_only if "'HH'" in line]


def test_what_cannot_physically_work_is_refused_and_nothing_is_written(tmp_path):
    before = applied_plan()
    after = json.loads(json.dumps(before))
    after["channels"][0]["patch"] = {"group": "LCL", "sockets": [40], "stated": True}
    show = _sheeted(tmp_path, before)
    files = {p.name: p.read_bytes() for p in show.iterdir()}
    with pytest.raises(promote.PromoteError, match="cannot be kept as it stands"):
        promote.keeping(show, before, after, "change 3")
    assert {p.name: p.read_bytes() for p in show.iterdir()} == files


def test_a_show_with_no_plan_cannot_keep_a_change(tmp_path):
    with pytest.raises(promote.PromoteError, match="no plan.json"):
        promote.keeping(tmp_path, applied_plan(), applied_plan(), "change 1")


def test_in_plan_reads_through_old_spellings_and_settled_widths():
    before = _plan_with_aes50()
    change_set = patch.empty_change_set("AES50-A off")
    change_set["modify"] = [_matrix_without_a()]
    after = _changed(before, change_set, "Remove the AES50-A outputs")
    assert not promote.in_plan(before, before, after)
    assert promote.in_plan(after, before, after)
    fields = promote.changed_fields(promote._normal(before), promote._normal(after))
    assert {(s, k) for s, k, _f in fields} == {("outputs", "Matrix 1")}
