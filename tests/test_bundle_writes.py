"""The files in a show are written whole or not at all.

- `bundle.atomic_write`: a new file beside the old, renamed over it, so a
  failure part way leaves the old file as it was;
- `plan_history.write_plan` never leaves a show without `plan.json`;
- Back out restores only a plan, and says so when it was made in another
  folder;
- a capture is all or nothing;
- `outputs.csv` and `user.csv` are spliced, as the input list and the bus
  sheet are: an untouched row, the BOM, the line ending and a column of the
  engineer's own stay;
- Keep says a field is in plan.json only when no edited row says it.
"""

from __future__ import annotations

import json
import os
import stat

import pytest

from atoo import bundle, capture, cli, outputs_sheet, plan_history, promote, source_edit, user_sheet
from atoo.snapshot import load_snapshot
from test_amend import applied_plan
from test_capture import CHURCH
from test_patch_promote import _sheeted


# ---- atomic_write ---------------------------------------------------------------------------

def test_atomic_write_replaces_the_file_whole_and_keeps_its_mode(tmp_path):
    path = tmp_path / "busses.csv"
    path.write_text("old\n")
    os.chmod(path, 0o640)
    bundle.atomic_write(path, "new\r\n")
    assert path.read_bytes() == b"new\r\n"                 # the line ending is the text's
    assert stat.S_IMODE(path.stat().st_mode) == 0o640
    assert [p.name for p in tmp_path.iterdir()] == ["busses.csv"]


def test_a_write_that_fails_part_way_leaves_the_old_file_and_no_scrap(tmp_path, monkeypatch):
    path = tmp_path / "plan.json"
    path.write_text('{"channels": []}\n')

    def full_disk(*_args, **_kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "replace", full_disk)
    with pytest.raises(OSError):
        bundle.atomic_write(path, '{"channels": [1]}\n')
    assert path.read_text() == '{"channels": []}\n'
    assert [p.name for p in tmp_path.iterdir()] == ["plan.json"]


# ---- write_plan ------------------------------------------------------------------------------

def test_a_plan_that_cannot_be_written_leaves_the_show_as_it_was(tmp_path):
    """`json.dumps` used to run after the old plan was moved aside: a plan it
    could not write left the show with no plan.json."""
    path = tmp_path / "plan.json"
    plan_history.write_plan(path, applied_plan(), by="x")
    before = path.read_bytes()
    broken = {**applied_plan(), "notes": {1, 2}}             # a set: not JSON
    with pytest.raises(TypeError):
        plan_history.write_plan(path, broken, by="this Save")
    assert path.read_bytes() == before
    assert not (tmp_path / "plan.previous.json").exists()


def test_a_write_stopped_between_its_two_files_still_leaves_plan_json(tmp_path, monkeypatch):
    path = tmp_path / "plan.json"
    plan_history.write_plan(path, applied_plan(), by="x")
    before = path.read_bytes()
    real = bundle.atomic_write

    def stopped(target, data):
        if os.path.basename(target) == "plan.json":
            raise OSError(5, "Input/output error")
        return real(target, data)

    monkeypatch.setattr(bundle, "atomic_write", stopped)
    with pytest.raises(OSError):
        plan_history.write_plan(path, {**applied_plan(), "x": 1}, by="this Save")
    assert path.read_bytes() == before
    assert (tmp_path / "plan.previous.json").read_bytes() == before


# ---- Back out --------------------------------------------------------------------------------

def _recorded(plan: dict, folder) -> dict:
    plan = json.loads(json.dumps(plan))
    plan.setdefault("meta", {})["input_list"] = {
        "path": str(folder / "input.csv"), "absolute_path": str(folder / "input.csv"),
        "bundle_relative_path": "input.csv", "sha256": "0" * 64}
    return plan


def test_back_out_refuses_what_is_not_a_plan(tmp_path):
    (tmp_path / "plan.json").write_text(json.dumps(applied_plan()))
    (tmp_path / "plan.previous.json").write_text("{}")
    result = plan_history.back_out(tmp_path)
    assert not result.restored and "does not load as a plan" in result.lines[0]
    assert json.loads((tmp_path / "plan.json").read_text()) == applied_plan()


def test_back_out_restores_a_plan_made_elsewhere_and_says_so(tmp_path):
    """A plan recorded in another folder can be restored, so it is (an explicit
    Back out is carried out), with a WARNING naming the folder: the ordinary
    case is a show folder moved or renamed and then rebuilt."""
    show, other = tmp_path / "show", tmp_path / "festival"
    show.mkdir()
    previous = _recorded(applied_plan(), other)
    (show / "plan.json").write_text(json.dumps(_recorded(applied_plan(), show)))
    (show / "plan.previous.json").write_text(json.dumps(previous))
    result = plan_history.back_out(show)
    assert result.restored
    warning = (f"WARNING: plan.previous.json was made in {other}, not this show's folder; "
               "restored all the same.")
    assert result.lines[1] == warning and result.warning == warning
    assert warning in result.message()
    assert json.loads((show / "plan.json").read_text()) == previous
    assert not (show / "plan.previous.json").exists()


def test_the_back_out_command_prints_the_warning(tmp_path, capsys):
    show, other = tmp_path / "show", tmp_path / "festival"
    show.mkdir()
    (show / "plan.json").write_text(json.dumps(_recorded(applied_plan(), show)))
    (show / "plan.previous.json").write_text(json.dumps(_recorded(applied_plan(), other)))
    assert cli.main(["back-out", "--show", str(show)]) == 0
    assert f"WARNING: plan.previous.json was made in {other}" in capsys.readouterr().out


def test_back_out_restores_in_a_copied_folder(tmp_path):
    """A copied bundle's plan still names the folder it was copied from in the
    records nothing rewrote: the previous plan from there is this show's."""
    original, copy = tmp_path / "show", tmp_path / "show-copy"
    copy.mkdir()
    (copy / "plan.json").write_text(json.dumps(_recorded(applied_plan(), original)))
    (copy / "plan.previous.json").write_text(json.dumps(_recorded(applied_plan(), original)))
    result = plan_history.back_out(copy)
    assert result.restored and result.warning is None


def test_back_out_restores_a_plan_that_records_no_folder(tmp_path):
    (tmp_path / "plan.json").write_text(json.dumps(_recorded(applied_plan(), tmp_path)))
    (tmp_path / "plan.previous.json").write_text(json.dumps(applied_plan()))
    result = plan_history.back_out(tmp_path)
    assert result.restored and result.warning is None


# ---- capture ---------------------------------------------------------------------------------

@pytest.fixture
def captured():
    state = capture.state_from_snap(load_snapshot(CHURCH), "wing-full")
    return capture.capture_desk(state, console_model="wing-full", made_from="snap",
                                captured="2026-10-24", snapshot="captures/church.snap")


def test_a_capture_that_fails_part_way_leaves_nothing(tmp_path, captured):
    """The sheets were written, then the plan failed: the half bundle used to
    stay, and the next capture stepped past it to `name-2`."""
    captured.plan["notes"] = {1, 2}                           # cannot be written
    target = tmp_path / "church"
    with pytest.raises(TypeError):
        capture.write_bundle(captured, target, evidence_name="church.snap", evidence=b"{}")
    assert list(tmp_path.iterdir()) == []
    assert capture.free_directory(tmp_path, "church") == target


def test_a_capture_is_written_whole_with_records_naming_where_it_is(tmp_path, captured):
    target = tmp_path / "church"
    written = capture.write_bundle(captured, target, evidence_name="church.snap", evidence=b"{}")
    assert all(p.is_file() and target in p.parents for p in written)
    assert [p.name for p in tmp_path.iterdir()] == ["church"]
    meta = json.loads((target / "plan.json").read_text())["meta"]
    assert meta["input_list"]["absolute_path"] == str(target / "input.csv")
    from atoo import conventions_ref
    assert meta["bus_sheet"]["sha256"] == conventions_ref.file_sha256(target / "busses.csv")


def test_the_capture_command_says_a_write_it_could_not_finish(tmp_path, monkeypatch, capsys):
    def no_room(*_args, **_kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(capture, "write_bundle", no_room)
    code = cli.main(["capture", "--snap", str(CHURCH), "--console-model", "wing-full",
                     "--dir", str(tmp_path)])
    assert code == 1
    err = capsys.readouterr().err
    assert "No space left on device -- nothing was left there; the capture is all or nothing" \
        in err


# ---- outputs.csv and user.csv, spliced ------------------------------------------------------

def _direct(*sockets) -> dict:
    return {"channels": [], "direct_outputs": [
        {"group": "LCL", "socket": n, "source": {"group": "A", "index": src}}
        for n, src in sockets]}


def test_outputs_follow_keeps_the_bom_crlf_and_a_column_of_his_own():
    text = ("﻿output,source,notes,color\r\n"
            "LCL 1,A 1,the split,red\r\n"
            "LCL 2,  A 2 ,,blue\r\n")
    new, said = outputs_sheet.follow_plan(text, _direct((1, 1), (2, 2)), _direct((1, 1), (2, 5)),
                                          complete=False)
    assert said == ["LCL 2 from AES50-A 5"]
    assert new == ("﻿output,source,notes,color\r\n"
                   "LCL 1,A 1,the split,red\r\n"           # untouched: to the byte
                   "LCL 2,AES50-A 5,,blue\r\n")


def test_user_sheet_keep_keeps_the_bom_crlf_and_a_column_of_his_own():
    def plan(index):
        return {"channels": [], "user_sources": [
            {"slot": 25, "source": {"group": "LCL", "index": 5}},
            {"slot": 26, "source": {"group": "LCL", "index": index}}]}

    rows = user_sheet.rows_from_plan(plan(6))
    text = "﻿slot,source,tap,leg,name,who\r\n" + "".join(
        f"{r['slot']},{r['source']},,,,{who}\r\n" for r, who in zip(rows, ["Sam", "Ali"]))
    edit = promote._user_edit(text, plan(6), plan(7))
    assert edit.after.startswith("﻿slot,source,tap,leg,name,who\r\n")
    lines = edit.after.split("\r\n")
    assert lines[1] == text.split("\r\n")[1]                  # untouched: to the byte
    assert lines[2].endswith(",Ali") and "LCL 7" in lines[2]


def test_a_sheet_that_cannot_be_read_is_not_kept_over(tmp_path):
    show = _sheeted(tmp_path, applied_plan())
    after = json.loads(json.dumps(applied_plan()))
    after["direct_outputs"] = [{"group": "LCL", "socket": 5,
                                "source": {"group": "A", "index": 1}}]
    (show / "outputs.csv").write_text('output,source,notes\nLCL 5,A 2,\nLCL 6,"A 3"x,\n')
    files = {p.name: p.read_bytes() for p in show.iterdir()}
    with pytest.raises(promote.PromoteError, match="cannot be kept as it stands.*outputs.csv"):
        promote.keeping(show, applied_plan(), after, "change 1")
    assert {p.name: p.read_bytes() for p in show.iterdir()} == files


def test_the_bom_survives_a_column_added_to_the_input_list():
    text = "﻿patch,name\nA 1,Kick\n"
    new, summary = source_edit.splice_input_list(
        text, [{"line": 0, "values": {"channel": "3"}}])
    assert summary["columns_added"] == ["channel"] and new.startswith("﻿")


# ---- Keep: what is in plan.json only ---------------------------------------------------------

def _blank_sources(show):
    text = (show / "busses.csv").read_text()
    _header, records, _end = source_edit.read_records(text)
    new, _ = source_edit.splice_bus_sheet(
        text, [{"line": i, "values": {"sources": ""}} for i in range(len(records))])
    (show / "busses.csv").write_text(new)


def test_a_strip_renamed_while_its_input_keeps_its_name_is_plan_only(tmp_path):
    before = applied_plan()
    after = json.loads(json.dumps(before))
    channel = after["channels"][0]
    channel.setdefault("source", {}).setdefault("input", channel["name"])
    channel["name"] = "KICK IN"
    show = _sheeted(tmp_path, before)
    _blank_sources(show)
    kept = promote.keeping(show, before, after, "change 1")
    assert kept.plan_only == ["channel 'KICK IN' (ch:1): name"]
    assert "the change, as the sheets now say it" not in kept.summary()
    assert "name (in plan.json only)" in kept.summary()


def test_a_send_taken_off_against_a_blank_sources_cell_is_plan_only(tmp_path):
    before = applied_plan()
    after = json.loads(json.dumps(before))
    after["channels"][0]["bus_sends"].pop(0)
    show = _sheeted(tmp_path, before)
    _blank_sources(show)
    kept = promote.keeping(show, before, after, "change 2")
    assert kept.plan_only == ["channel 'Kick' (ch:1): bus_sends"]
    assert any("kept in plan.json only" in line for line in kept.infos)


def test_a_bus_save_brings_outputs_csv_along_and_keeps_his_column(tmp_path, captured):
    """The page's way to the same splice: a Save of busses.csv that moves Bus 9
    from LCL 1-2 to AUX 1-2 on a sheet saved from a spreadsheet (BOM, CRLF and
    a `color` column)."""
    from conftest import require_fastapi_testclient
    from test_sheets import _bus_save

    fastapi_testclient = require_fastapi_testclient()
    from atoo.webui import create_app

    directory = tmp_path / "church"
    capture.write_bundle(captured, directory, evidence_name="church.snap", evidence=b"{}")
    path = directory / "outputs.csv"
    lines = path.read_text().splitlines()
    lines = [lines[0] + ",color"] + [line + (",red" if "Bus 9" in line else ",")
                                     for line in lines[1:]]
    path.write_bytes(("﻿" + "\r\n".join(lines) + "\r\n").encode("utf-8"))
    untouched = [line for line in lines[1:] if "Bus 9" not in line]
    with fastapi_testclient.TestClient(create_app(initial_bundle=str(directory))) as client:
        client.directory = directory
        r = _bus_save(client, {"Bus 9": {"outputs": "AUX 1-2"}})
    assert r.status_code == 200, r.text
    assert "outputs.csv follows:" in r.json()["message"]
    text = path.read_bytes().decode("utf-8")
    assert text.startswith("﻿output,source,notes,color\r\n")
    rows = text[1:].split("\r\n")
    assert all(line in rows for line in untouched)
    assert "AUX 1,Bus 9 L,," in text and "LCL 1,Bus 9 L" not in text
