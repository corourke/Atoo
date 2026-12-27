"""`atoo patch "..." --confirm` with no `--change-set` writes
the change set its preview showed, not a second compile.

A preview compiles the change with the model. A `--confirm` run used to
compile it again and write that, so a model that answered differently the
second time wrote a change nobody had read. A clean preview now keeps its
change set in the show, and a `--confirm` of the same change, on the same
plan, desk and flags, writes that one with no second model call.

The model here answers differently each time it is asked: the first answer
puts the horns on strips 21-23, the second on 23-25.
"""

from __future__ import annotations

import json

from atoo import cli, journal_stack, patch
from test_patch import HORNS_TEXT, _bundle, _patch, _reply, desk, horns_change_set, model  # noqa: F401

FIRST = horns_change_set(20)       # placed on strips 21-23
SECOND = horns_change_set(23)      # placed on strips 23-25


def _names(desk, strips) -> list:
    return [desk.state.get(f"/ch/{n}/name", ("",))[0] for n in strips]


def test_confirm_writes_the_change_set_the_preview_showed(tmp_path, desk, model, capsys):
    show = _bundle(tmp_path)
    model.response = _reply(FIRST)
    assert _patch(show) == 0, capsys.readouterr()
    capsys.readouterr()
    model.response = _reply(SECOND)
    assert _patch(show, confirm=True) == 0, capsys.readouterr()
    out = capsys.readouterr().out
    assert len(model.calls) == 1, "the confirm asked the model again"
    assert _names(desk, (21, 22, 23)) == ["Trumpet", "Trombone", "T.Sax"]
    assert _names(desk, (24, 25)) != ["Trombone", "T.Sax"]
    assert "the change set your preview compiled" in out
    assert "model call: none (the preview" in out
    [entry] = journal_stack.entries(show)
    assert entry.change["text"] == HORNS_TEXT


def test_with_no_preview_the_confirm_compiles_and_says_so(tmp_path, desk, model, capsys):
    show = _bundle(tmp_path)
    model.response = _reply(SECOND)
    assert _patch(show, confirm=True) == 0, capsys.readouterr()
    out = capsys.readouterr().out
    assert len(model.calls) == 1
    assert _names(desk, (23, 24, 25)) == ["Trumpet", "Trombone", "T.Sax"]
    assert "NOTE no preview of this change" in out


def test_a_preview_of_other_words_is_not_written(tmp_path, desk, model, capsys):
    show = _bundle(tmp_path)
    model.response = _reply(FIRST)
    assert _patch(show, text="the horns, please") == 0, capsys.readouterr()
    capsys.readouterr()
    model.response = _reply(SECOND)
    assert _patch(show, confirm=True) == 0, capsys.readouterr()
    out = capsys.readouterr().out
    assert len(model.calls) == 2
    assert _names(desk, (23, 24, 25)) == ["Trumpet", "Trombone", "T.Sax"]
    assert "NOTE the last preview in this show was of another change" in out


def test_a_preview_of_another_plan_is_not_written(tmp_path, desk, model, capsys):
    """The plan changed after the preview (a Keep, a rebuild): the preview
    reviewed a different merge, so the confirm compiles afresh."""
    show = _bundle(tmp_path)
    model.response = _reply(FIRST)
    assert _patch(show) == 0, capsys.readouterr()
    # Saved again since (as a Keep or a step 04 Save does): another file.
    plan = json.loads((show / "plan.json").read_text())
    (show / "plan.json").write_text(json.dumps(plan, indent=2) + "\n")
    capsys.readouterr()
    model.response = _reply(SECOND)
    assert _patch(show, confirm=True) == 0, capsys.readouterr()
    out = capsys.readouterr().out
    assert len(model.calls) == 2
    assert "NOTE the last preview in this show was made" in out


def test_a_preview_is_written_once(tmp_path, desk, model, capsys):
    """After the write the desk has moved on (a journal more), so a second
    confirm of the same words does not write the same preview again."""
    show = _bundle(tmp_path)
    model.response = _reply(FIRST)
    assert _patch(show) == 0, capsys.readouterr()
    assert _patch(show, confirm=True) == 0, capsys.readouterr()
    assert len(model.calls) == 1
    capsys.readouterr()
    assert _patch(show, confirm=True) in (0, 2), capsys.readouterr()
    assert len(model.calls) == 2


def test_a_change_set_given_is_written_whatever_the_preview(tmp_path, desk, model, capsys):
    show = _bundle(tmp_path)
    model.response = _reply(FIRST)
    assert _patch(show) == 0, capsys.readouterr()
    given = tmp_path / "second.json"
    given.write_text(json.dumps(patch.saved_change_set(SECOND, HORNS_TEXT)))
    assert cli.main(["patch", "--show", str(show), "--change-set", str(given),
                     "--console", "198.51.100.9", "--no-progress", "--confirm"]) == 0, \
        capsys.readouterr()
    assert _names(desk, (23, 24, 25)) == ["Trumpet", "Trombone", "T.Sax"]
