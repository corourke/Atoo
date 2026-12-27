"""An earlier change, from the maintainer's desk
test of 2026-11-04.

Every show here is built in the test; nothing under `examples/` is read.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pytest

from atoo import cli
from atoo.cli import main


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setattr(Path, "home", lambda: h)
    return h


def _workspace_with(home: Path, name: str) -> Path:
    workspace = home / "Documents" / "Atoo"
    (workspace / name).mkdir(parents=True)
    (home / ".atoo.config").write_text('[workspace]\ndefault = "~/Documents/Atoo"\n')
    return workspace / name


# -- 1. `--show NAME` finds the show in the working folder ----------------------------------------

def test_a_bare_show_name_not_here_opens_the_one_in_the_working_folder_and_says_so(
        home, tmp_path, monkeypatch, capsys):
    show = _workspace_with(home, "touringband")
    elsewhere = tmp_path / "somewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    opened = cli._open_bundle(argparse.Namespace(show="touringband"))
    assert opened.directory == show
    err = capsys.readouterr().err
    assert "--show touringband: not a folder here, so the one in the working folder" in err
    assert str(show) in err


def test_a_show_folder_here_wins_over_the_working_folder(home, tmp_path, monkeypatch, capsys):
    _workspace_with(home, "touringband")
    monkeypatch.chdir(tmp_path)
    (tmp_path / "touringband").mkdir()
    opened = cli._open_bundle(argparse.Namespace(show="touringband"))
    assert opened.directory == Path("touringband")
    assert "working folder" not in capsys.readouterr().err


def test_a_path_is_never_looked_for_in_the_working_folder(home, tmp_path, monkeypatch):
    _workspace_with(home, "touringband")
    monkeypatch.chdir(tmp_path)
    from atoo import bundle
    with pytest.raises(bundle.BundleError):
        cli._open_bundle(argparse.Namespace(show="shows/touringband"))


def test_ui_opens_a_show_from_the_working_folder_and_names_it(home, tmp_path, monkeypatch, capsys,
                                                               stub_ui_server):
    show = _workspace_with(home, "touringband")
    elsewhere = tmp_path / "somewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    assert main(["ui", "--show", "touringband", "--port", "0", "--no-browser"]) == 0
    out = capsys.readouterr().out
    assert f"Show: {show.resolve()}\n" in out
