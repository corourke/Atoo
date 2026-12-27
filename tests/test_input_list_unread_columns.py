"""A column Atoo does not read is announced, not silently passed over.

A tester's own list had `Desc`, `Mic` and `Stand`: columns Atoo's code
does not read (the file goes to the model as written, so the model sees them,
but step 02 shows an empty MODEL column and nothing said why). The build says
which columns its code left alone, at NOTE, so a `Mic` column that was meant
to be `model` is seen at the first build.
"""

from atoo.input_list import unread_columns_finding

LIST = (
    '"Channel","Patch","Desc","Name","Category","Type","Mic","Phantom","Stand"\n'
    '"1","LCL 1","John M; Drums","Kick","drums","Mic","Beta 91a","Yes","NA"\n'
)


def test_names_every_column_the_code_does_not_read():
    found = unread_columns_finding(LIST, where="input.csv")
    assert found is not None
    assert found.code == "input-list.unread-columns"
    assert "'Desc'" in found.message and "'Mic'" in found.message and "'Stand'" in found.message
    assert "'Name'" not in found.message and "'Channel'" not in found.message
    assert "model" in found.fix  # points at the column Mic probably meant


def test_known_columns_in_any_case_are_not_flagged():
    text = '"NAME","Category","TYPE","Phantom","Notes"\n"Kick","drums","Mic","Yes",""\n'
    assert unread_columns_finding(text) is None


def test_a_blank_header_cell_is_not_a_column():
    text = 'name,category,type,phantom,\nKick,drums,Mic,TRUE,\n'
    assert unread_columns_finding(text) is None


def test_an_unreadable_list_says_nothing_here():
    assert unread_columns_finding("") is None


def test_build_step_02_shows_the_note_as_soon_as_the_list_loads(tmp_path):
    """The Build page said nothing: `Mic` was ignored and step 02's Model
    column came up empty with no explanation. The note is step 02's own
    finding, so it is in the dock before any build is run."""
    from conftest import require_fastapi_testclient

    fastapi_testclient = require_fastapi_testclient()
    from atoo.webui import create_app

    show = tmp_path / "show"
    show.mkdir()
    (show / "input.csv").write_text(LIST, encoding="utf-8")
    app = create_app(initial_bundle=str(show))
    with fastapi_testclient.TestClient(app) as c:
        source = c.get("/api/build/sources").json()["input_list"]
    notes = [f for f in source["findings"] if f["code"] == "input-list.unread-columns"]
    assert len(notes) == 1
    assert notes[0]["severity"] == "note"
    assert "'Mic'" in notes[0]["message"] and "'Desc'" in notes[0]["message"]
    assert "show/input.csv" in notes[0]["where"] or "input.csv" in notes[0]["where"]


def test_a_list_with_only_atoos_columns_gets_no_note(tmp_path):
    from conftest import require_fastapi_testclient

    fastapi_testclient = require_fastapi_testclient()
    from atoo.webui import create_app

    show = tmp_path / "show"
    show.mkdir()
    (show / "input.csv").write_text(
        "channel,patch,name,category,type,model,phantom\n1,LCL 1,Kick,drums,Mic,Beta 91A,TRUE\n",
        encoding="utf-8")
    app = create_app(initial_bundle=str(show))
    with fastapi_testclient.TestClient(app) as c:
        source = c.get("/api/build/sources").json()["input_list"]
    assert not [f for f in source["findings"] if f["code"] == "input-list.unread-columns"]
