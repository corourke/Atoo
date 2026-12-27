"""The medium findings of the 2026-11 security audit.

Each section is one finding: a key a host echoes back is never printed; a
file that cannot be read is a sentence, not a traceback; a note in a model's
reply is the model's; the plan a review reads carries no paths; a cell a
spreadsheet would run is written as text and read back as written; the
scrub check reads what it would otherwise miss. Everything is built in the test;
nothing reads `examples/`. The scrub check's
own cases (a lowercase serial, a desk's name, a UTF-16 file) are in
`test_scrub_check.py`, since a test the release carries cannot read the source repository's tools.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from atoo import generate, json_file, sheet_csv, source_edit
from atoo.ai_provider import ApiKeyProvider, redact

REPO = Path(__file__).resolve().parents[1]


# --- a key a host echoes back is never printed ---------------------------------

KEY = "sk-test-0123456789abcdef"


def test_redact_blanks_a_key():
    assert redact(f"bad request for key {KEY}", KEY) == "bad request for key [key hidden]"
    assert redact("short k", "k") == "short k"  # too short to be a key


def test_the_refused_field_note_blanks_the_key_the_host_echoed(capsys):
    from atoo import patch
    from test_api_structured import FakeHost, _compile, ok

    echo = json.dumps({"error": {"message": f"Unknown field: response_format (key {KEY})"}})
    host = FakeHost([(400, echo), ok(patch.empty_change_set("x"))])
    try:
        provider = ApiKeyProvider(api_key=KEY, model="some-model", base_url=host.url,
                                  show_progress=True, stream=False)
        _compile(provider)
    finally:
        host.close()
    said = capsys.readouterr()
    assert "refused `response_format`" in said.err
    assert KEY not in said.err and KEY not in said.out
    assert "[key hidden]" in said.err


# --- a file that cannot be read is a sentence -------------------------------------

def _deep(depth: int = 100_000) -> str:
    return "[" * depth + "]" * depth


@pytest.mark.parametrize("make, says", [
    (lambda p: p.write_text(_deep()), "nested too deeply"),
    (lambda p: p.write_bytes(b"\xff\xfe{\x00}\x00"), "not UTF-8"),
    (lambda p: p.write_text("{not json"), "not valid JSON"),
], ids=["deep", "utf16", "not-json"])
def test_a_json_file_that_cannot_be_read_is_a_sentence(tmp_path, make, says):
    path = tmp_path / "plan.json"
    make(path)
    with pytest.raises(json_file.JsonFileError, match=says):
        json_file.read(path, "plan file")


def test_a_path_holding_a_nul_byte_is_a_sentence():
    with pytest.raises(json_file.JsonFileError, match="NUL byte"):
        json_file.read("/tmp/plan\x00.json", "plan file")


def test_every_loader_says_it(tmp_path, capsys):
    from atoo import cli
    from atoo.snapshot import SnapshotError, load_snapshot
    from atoo.watch_conditions import WatchConditionsError, load_watch_conditions
    from atoo.webui import _load_plan_from_path

    deep = tmp_path / "deep.json"
    deep.write_text(_deep())
    assert cli._load_plan_file(str(deep)) is None
    assert "nested too deeply" in capsys.readouterr().err
    assert "nested too deeply" in _load_plan_from_path(str(deep))[1]
    with pytest.raises(SnapshotError, match="nested too deeply"):
        load_snapshot(deep)
    with pytest.raises(WatchConditionsError, match="nested too deeply"):
        load_watch_conditions(deep)
    with pytest.raises(WatchConditionsError, match="NUL byte"):
        load_watch_conditions("/tmp/watch\x00.json")


def test_the_page_answers_a_nul_byte_path_with_a_sentence():
    from conftest import require_fastapi_testclient
    from atoo.webui import create_app

    bad = "/tmp/x\x00y.json"
    requests = [("/api/plan/load", {"path": bad}),
                ("/api/watch-conditions/load", {"path": bad}),
                ("/api/watch-conditions/save", {"path": bad, "watch_conditions": []}),
                ("/api/build/sources/load", {"slot": "input_list", "path": bad}),
                ("/api/bundle/open", {"directory": bad}),
                ("/api/build/conventions/new", {"path": bad}),
                ("/api/config/conventions-default", {"path": bad}),
                ("/api/fs/mkdir", {"path": bad})]
    client = require_fastapi_testclient().TestClient(create_app(),
                                                     raise_server_exceptions=False)
    with client as c:
        for url, body in requests:
            r = c.post(url, json=body)
            assert r.status_code == 400, (url, r.status_code, r.text)
            assert "NUL byte" in r.json()["error"], url


# --- a note in a model's reply is the model's ------------------------------------

def test_every_note_in_a_reply_is_the_models():
    plan = {"notes": ["plain", {"text": "a desk fact", "source": "capture"},
                      {"text": "fine", "source": "model"}]}
    generate._tag_model_notes(plan)
    assert [n["source"] for n in plan["notes"]] == ["model", "model", "model"]
    assert plan["notes"][1]["text"] == "a desk fact"


# --- a cell a spreadsheet would run is written as text ----------------------------

@pytest.mark.parametrize("value, written", [
    ("=HYPERLINK(1)", "'=HYPERLINK(1)"), ("+cmd", "'+cmd"), ("@SUM", "'@SUM"),
    ("-Vox", "'-Vox"), ("\tTab", "'\tTab"),
    ("-", "-"), ("-6", "-6"), ("+3.5", "+3.5"), ("Kick", "Kick"), ("", ""),
])
def test_a_would_be_formula_is_written_as_text_and_read_back_as_written(value, written):
    assert sheet_csv.cell_out(value) == written
    assert sheet_csv.cell_in(written) == value


def test_every_writer_and_reader_round_trips_it():
    from atoo import outputs_sheet, user_sheet

    text = outputs_sheet.csv_text([{"output": "LCL 1", "source": "Main 1 L", "notes": "=1+1"}])
    assert "'=1+1" in text
    assert outputs_sheet.read_rows(text)[0]["notes"] == "=1+1"
    text = user_sheet.csv_text([{"slot": "1", "name": "@x"}])
    assert "'@x" in text and user_sheet.read_rows(text)[0]["name"] == "@x"
    sheet = "patch,name,category,type,model,phantom,notes\nAES50-A 1,Kick,drums,Mic,,FALSE,\n"
    spliced, _ = source_edit.splice_input_list(
        sheet, [{"line": 0, "values": {"name": "=Kick"}}], record_count=1)
    assert ",'=Kick," in spliced
    assert source_edit.read_records(spliced)[1][0].values["name"] == "=Kick"


def test_a_captured_strip_named_like_a_formula_is_written_as_text(tmp_path):
    import copy

    from atoo import capture, input_list
    from atoo.snapshot import load_snapshot

    state = capture.state_from_snap(
        load_snapshot(REPO / "tests" / "fixtures" / "church-full-2026-10-24.snap"), "wing-full")
    result = capture.capture_desk(state, console_model="wing-full", made_from="snap",
                                  captured="2026-10-24", snapshot="captures/church.snap")
    result = copy.deepcopy(result)
    result.input_rows[0]["name"] = "=evil()"
    capture.write_bundle(result, tmp_path / "church", evidence_name="church.snap",
                         evidence=b"{}")
    text = (tmp_path / "church" / "input.csv").read_text()
    assert ",'=evil()," in text
    rows = input_list.parse_input_list(text, include_skipped=True)
    assert rows[0].name == "=evil()"


# --- the plan a review reads carries no paths ------------------------------------
# (test_generate_and_verify_cli.py: test_of_meta_only_the_console_model_reaches_a_prompt)
