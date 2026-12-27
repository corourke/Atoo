"""input.csv has one definition of its columns: `input_list.
ALL_COLUMNS`, in the order a file Atoo writes has them, with
`REQUIRED_COLUMNS`. Each place that names the columns reads it, and these
tests fail when one drifts: capture's header, the columns the page is
served (and Build 04's subset), and the columns a Save may write and where
it puts one it adds. The docs' tables are held to it by
`tests/test_input_columns_docs.py`.
"""

from __future__ import annotations

import pytest

from atoo import capture, source_edit
from atoo.input_list import (ALL_COLUMNS, REQUIRED_COLUMNS, TABLE_COLUMNS, InputListError,
                             InputRow, parse_input_list)

from conftest import require_fastapi_testclient  # noqa: E402


def test_the_one_order_is_channel_first():
    assert ALL_COLUMNS == ("order", "channel", "patch", "name", "category", "type", "model",
                           "phantom", "preset", "dca", "mute_group", "notes", "stagebox")
    assert set(REQUIRED_COLUMNS) <= set(ALL_COLUMNS)
    assert TABLE_COLUMNS == ("channel", "patch", "name", "category", "type", "phantom", "dca",
                             "mute_group")


def test_capture_writes_the_one_order_less_what_a_desk_does_not_state():
    assert capture.INPUT_COLUMNS == tuple(c for c in ALL_COLUMNS if c not in ("order", "preset", "stagebox"))


def test_a_row_reads_back_every_column_as_the_file_says_it():
    text = ("order,channel,patch,name,category,type,model,phantom,preset,dca,mute_group,notes,"
            "stagebox\n"
            "7,Aux 3,OFF,Kick,drums,Mic,Beta 91,TRUE,Kick In,DRUMS;ALL,BAND,riser,Pink 12\n")
    (row,) = parse_input_list(text)
    assert row.cells() == {"order": "7", "channel": "Aux 3", "patch": "OFF", "name": "Kick",
                           "category": "drums", "type": "Mic", "model": "Beta 91",
                           "phantom": True, "preset": "Kick In", "dca": "DRUMS;ALL",
                           "mute_group": "BAND", "notes": "riser", "stagebox": "Pink 12"}
    assert list(InputRow(name="x", category="y", type="Mic", phantom=False).cells()) == list(
        ALL_COLUMNS)


def test_a_save_writes_any_column_and_adds_one_in_its_place():
    text = "name,category,type,phantom\nKick,drums,Mic,FALSE\n"
    values = {"order": "1", "channel": "9", "patch": "LCL 1", "model": "SM57", "preset": "Kick In",
              "dca": "DRUMS", "mute_group": "BAND", "notes": "riser", "stagebox": "A 1"}
    out, summary = source_edit.splice_input_list(text, [{"line": 0, "values": values}])
    assert out.splitlines()[0].split(",") == list(ALL_COLUMNS)
    assert sorted(summary["columns_added"]) == sorted(values)


def test_a_save_keeps_a_files_own_order():
    text = "name,phantom,category,type\nKick,FALSE,drums,Mic\n"
    out, _ = source_edit.splice_input_list(text, [{"line": 0, "values": {"name": "Kick In"}}])
    assert out.splitlines()[0] == "name,phantom,category,type"


def test_stagebox_is_carried_as_written_and_never_read_as_a_socket():
    (row,) = parse_input_list("patch,name,category,type,phantom,stagebox\n"
                              "LCL 1,Kick,drums,Mic,FALSE,not a socket 99\n")
    assert row.stagebox == "not a socket 99" and row.patch == "LCL 1"


def test_socket_is_refused_not_dropped():
    with pytest.raises(InputListError, match="'socket' -- the column is called 'patch' now"):
        parse_input_list("socket,name,category,type,phantom\nLCL 1,Kick,drums,Mic,FALSE\n")


fastapi_testclient = require_fastapi_testclient()


def test_the_page_is_served_the_one_definition(tmp_path):
    """The page draws step 02 from `columns`, checks `required` and draws
    Build 04 from `table_columns`; every validated row carries every
    column, so a channel, DCA or mute-group cell is never dropped."""
    from atoo.webui import create_app

    show = tmp_path / "show"
    show.mkdir()
    (show / "input.csv").write_text(
        "channel,patch,name,category,type,model,phantom,dca,mute_group,notes\n"
        "9,AES50-A 19,Kick,drums,Mic,,FALSE,DRUMS,ALL,\n")
    with fastapi_testclient.TestClient(create_app(initial_bundle=str(show))) as client:
        source = client.get("/api/build/sources").json()["input_list"]
    assert source["columns"] == list(ALL_COLUMNS)
    assert source["required"] == list(REQUIRED_COLUMNS)
    assert source["table_columns"] == list(TABLE_COLUMNS)
    (row,) = source["rows"]
    assert (row["channel"], row["dca"], row["mute_group"]) == ("9", "DRUMS", "ALL")
