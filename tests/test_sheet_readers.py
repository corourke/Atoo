"""A spreadsheet-exported or hand-edited file does not crash a command, and
the engine and the page read a sheet's header and true/false cells alike.

- An input list that is not UTF-8 (a spreadsheet's "Unicode text", one byte
  from another encoding) is refused with what to do -- save it as CSV
  UTF-8 -- by `build` and `verify`, not a traceback.
- One byte that is not UTF-8 in `~/.atoo.config` is one line and the file
  is ignored; every command still runs.
- A header is read the same way everywhere: `Name`, ` name` and `name` are
  one column, and a header holding two of them is refused.
- A phantom cell may say yes or no in any case; the engine and the page
  agree on every spelling.
- Two input names that differ only in case are refused, since every matcher
  reads them as one.

Everything is built in the test; nothing reads `examples/`.
"""

from __future__ import annotations

import pytest

from atoo import config, sheet_csv, source_edit
from atoo.input_list import InputListError, load_input_list, parse_input_list

HEADER = "name,category,type,phantom,patch"
ROWS = "Kick,drums,Mic,FALSE,LCL 1\nVox,vocals,Mic,TRUE,LCL 2\n"


# --- a file that is not UTF-8 -------------------------------------------------

@pytest.mark.parametrize("data", [
    (HEADER + "\n" + ROWS).encode("utf-16"),
    (HEADER + "\nCaf\xe9,drums,Mic,FALSE,LCL 1\n").encode("latin-1"),
], ids=["utf-16", "latin-1"])
def test_an_input_list_that_is_not_utf8_says_what_to_do(tmp_path, data):
    path = tmp_path / "input.csv"
    path.write_bytes(data)
    with pytest.raises(InputListError, match='save it as "CSV UTF-8"'):
        load_input_list(str(path))


def test_verify_says_it_in_one_line(tmp_path, capsys):
    from atoo import cli

    plan = tmp_path / "plan.json"
    plan.write_text('{"channels": [], "dcas": {}, "mute_groups": {}, "busses": {}, '
                    '"outputs": {}, "meta": {"console_model": "wing-compact"}}')
    path = tmp_path / "input.csv"
    path.write_bytes((HEADER + "\n" + ROWS).encode("utf-16"))
    assert cli.main(["verify", "--plan", str(plan), "--input", str(path)]) == 1
    err = capsys.readouterr().err
    assert 'save it as "CSV UTF-8"' in err and "Traceback" not in err


def test_a_utf8_list_with_a_byte_order_mark_still_reads(tmp_path):
    path = tmp_path / "input.csv"
    path.write_bytes(b"\xef\xbb\xbf" + (HEADER + "\n" + ROWS).encode())
    assert [r.name for r in load_input_list(str(path))] == ["Kick", "Vox"]


# --- ~/.atoo.config that is not UTF-8 ------------------------------------------

def test_a_config_file_that_is_not_utf8_is_ignored_with_one_line(tmp_path, monkeypatch, capsys):
    cfg = tmp_path / ".atoo.config"
    cfg.write_bytes(b'[conventions]\ndefault = "/srv/caf\xe9.md"\n')
    monkeypatch.setattr(config, "config_path", lambda: cfg)
    assert config._read_config() is None
    err = capsys.readouterr().err
    assert "not UTF-8" in err and "ignoring it" in err


# --- one header, one true/false ----------------------------------------------

@pytest.mark.parametrize("header", ["Name,Category,Type,Phantom,Patch",
                                    " name , category,TYPE,phantom,patch"])
def test_a_header_in_any_case_or_spacing_reads(header):
    rows = parse_input_list(header + "\n" + ROWS)
    assert [(r.name, r.phantom) for r in rows] == [("Kick", False), ("Vox", True)]


def test_a_header_naming_one_column_twice_is_refused():
    with pytest.raises(InputListError, match="'Name' and 'name', which are one column"):
        parse_input_list("Name,name,category,type,phantom\nKick,Kick,drums,Mic,FALSE\n")


def test_the_page_reads_the_header_as_the_engine_does():
    header, records, _ = source_edit.read_records("Name,Category,Type,Phantom\nKick,drums,Mic,no\n")
    assert header == ["name", "category", "type", "phantom"]
    assert records[0].values["name"] == "Kick"


@pytest.mark.parametrize("cell, value", [
    ("TRUE", True), ("true", True), ("True", True), ("yes", True), ("Yes", True), ("YES", True),
    ("1", True), ("FALSE", False), ("No", False), ("no", False), ("0", False), (" yes ", True),
])
def test_the_engine_and_the_page_agree_on_every_phantom_spelling(cell, value):
    rows = parse_input_list(f"{HEADER}\nKick,drums,Mic,{cell},LCL 1\n")
    assert rows[0].phantom is value
    assert source_edit.phantom_value(cell) is value


@pytest.mark.parametrize("cell", ["on", "maybe", "y"])
def test_a_phantom_word_that_is_neither_is_refused_by_both(cell):
    with pytest.raises(InputListError, match="must be TRUE or FALSE"):
        parse_input_list(f"{HEADER}\nKick,drums,Mic,{cell},LCL 1\n")
    assert source_edit.phantom_value(cell) is None


# --- two names that differ only in case ----------------------------------------

def test_two_names_that_differ_only_in_case_are_refused():
    with pytest.raises(InputListError, match="'KICK' differs only in case or spacing from 'Kick'"):
        parse_input_list(f"{HEADER}\nKick,drums,Mic,FALSE,LCL 1\nKICK,drums,Mic,FALSE,LCL 2\n")


def test_an_exact_duplicate_still_says_duplicate():
    with pytest.raises(InputListError, match="duplicate input name 'Kick'"):
        parse_input_list(f"{HEADER}\nKick,drums,Mic,FALSE,LCL 1\nKick,drums,Mic,FALSE,LCL 2\n")


def test_the_shared_vocabulary_is_one_place():
    assert sheet_csv.parse_bool("Yes") is True and sheet_csv.parse_bool("off") is None
    assert sheet_csv.header_name("﻿ Name ") == "name"
