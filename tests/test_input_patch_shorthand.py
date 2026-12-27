"""A stage-box socket written short in the patch column.

`A20`, `A 20`, `B31`, `C 7`, `SB A 3`, `Stagebox A 3` and `Stage box B 12`
are read as the AES50 socket they name (A, B and C are a WING's AES50
ports), range-checked as any socket is, and named once at INFO by the
build. `SD card 1` and `Dante 3` stay refused: each could be two pieces of
hardware. The strict grammar the rest of Atoo uses (a watch condition's
`patch`, a printed finding) is unchanged: it is only the patch column that
reads the short spellings.

No model is called: the build replays the Demo's frozen reply, as
`test_quiet_build.py` does. Nothing reads `examples/`.
"""

from __future__ import annotations

import json
import shutil

import pytest

from atoo import generate
from atoo.cli import main
from atoo.input_list import (build_text, check_patch, parse_input_list,
                             parse_socket_spec, shorthand_finding, stage_box_shorthand)

from test_quiet_build import DEMO, FIXTURES, _Replay  # noqa: E402


@pytest.mark.parametrize("written, expected", [
    ("A1", ("A", 1)), ("A 1", ("A", 1)), ("A20", ("A", 20)), ("A 20", ("A", 20)),
    ("B31", ("B", 31)), ("B 31", ("B", 31)), ("C 7", ("C", 7)), ("c7", ("C", 7)),
    ("SB A 3", ("A", 3)), ("Stagebox A 3", ("A", 3)), ("Stage box B 12", ("B", 12)),
    ("sb-c 4", ("C", 4)),
])
def test_a_short_stage_box_socket_is_read_as_its_aes50_socket(written, expected):
    assert stage_box_shorthand(written) == expected
    assert check_patch(written, "wing-compact")["patch"] == "AES50-%s %d" % expected


@pytest.mark.parametrize("written", ["SD card 1", "Dante 3", "D 4", "A", "AES 1",
                                     "AES50-A 3", "LCL 3", "Aux 3", ""])
def test_anything_else_is_not_a_shorthand(written):
    # AES50-A 3, LCL 3, Aux 3 and AES 1 are read already, by their own names.
    assert stage_box_shorthand(written) is None


def test_the_strict_grammar_still_refuses_a_bare_letter():
    assert parse_socket_spec("A 1") is None


def test_a_short_socket_past_the_ports_range_is_refused():
    verdict = check_patch("B 49", "wing-compact")
    assert not verdict["ok"]
    assert verdict["error"] == "AES50-B 49 is out of range: WING Compact has AES50-B 1-48"


def test_sd_card_and_dante_stay_refused():
    for written in ("SD card 1", "Dante 3"):
        assert not check_patch(written, "wing-compact")["ok"]


LIST = ("order,patch,name,category,type,phantom\n"
        "1,A20,Kick,drums,Mic,FALSE\n"
        "-,SB A 3,Spare,drums,Mic,FALSE\n"
        "3,Stagebox B 12,Snare,drums,Mic,FALSE\n"
        "4,LCL 2,Click,misc,Line,FALSE\n")


def test_a_row_holds_the_socket_and_remembers_what_the_file_says():
    kick, spare, snare, click = parse_input_list(LIST, include_skipped=True)
    assert (kick.patch, kick.patch_as_written) == ("AES50-A 20", "A20")
    assert (snare.patch, snare.patch_as_written) == ("AES50-B 12", "Stagebox B 12")
    assert (click.patch, click.patch_as_written) == ("LCL 2", "")
    # The page edits the file's own words.
    assert kick.cells()["patch"] == "A20"


def test_the_model_is_handed_the_socket_and_the_build_says_so_once():
    text = build_text(LIST)
    assert text.splitlines() == ["order,patch,name,category,type,phantom",
                                 "1,AES50-A 20,Kick,drums,Mic,FALSE",
                                 "3,AES50-B 12,Snare,drums,Mic,FALSE",
                                 "4,LCL 2,Click,misc,Line,FALSE"]
    found = shorthand_finding(parse_input_list(LIST, include_skipped=True), where="input.csv")
    assert found.severity.value == "note" and found.code == "input-list.patch-shorthand"
    # The skipped row is not built, so it is not named.
    assert found.message == (
        "2 patch cell(s) read as AES50 stage-box sockets (A, B and C are the desk's AES50 "
        "ports): Kick 'A20' as AES50-A 20; Snare 'Stagebox B 12' as AES50-B 12")
    assert shorthand_finding(parse_input_list("name,category,type,phantom\nK,d,Mic,FALSE\n")) \
        is None


def test_a_list_without_shorthand_reaches_the_model_to_the_byte():
    text = "patch,name,category,type,phantom\r\nAES50-A 1,Kick,drums,Mic,FALSE\r\n"
    assert build_text(text) == text


def test_a_short_socket_past_the_range_reaches_the_range_check_as_its_socket():
    # The loader reads the socket it names, and the desk's range check
    # (the one `AES50-A 49` meets) refuses it, as the test above shows.
    (row,) = parse_input_list("patch,name,category,type,phantom\nA 49,Kick,d,Mic,FALSE\n")
    assert (row.patch, row.patch_as_written) == ("AES50-A 49", "A 49")


def test_a_build_from_short_sockets_is_the_build_from_written_ones(tmp_path, monkeypatch,
                                                                    capsys):
    """The Demo, built twice from its frozen reply: once from its own
    input list and once with every AES50-A socket written `A<n>`. The two
    plans patch every channel alike, and the second says so at INFO."""
    monkeypatch.setattr(generate, "_DOMAIN", DEMO / "knowledge.md")
    monkeypatch.setenv("ATOO_RESOLVE", "0")

    def build(name, rewrite):
        work = tmp_path / name
        shutil.copytree(DEMO, work)
        csv = work / "demo-show" / "input.csv"
        csv.write_text(rewrite(csv.read_text()))
        provider = _Replay()
        monkeypatch.setattr("atoo.cli.provider_from_env", lambda *a, **k: provider)
        code = main(["build", "--show", str(work / "demo-show"),
                     "--conventions", str(work / "conventions.md"),
                     "--console-model", "wing-compact",
                     "--presets", str(FIXTURES / "channel_presets")])
        err = capsys.readouterr().err
        assert code == 0, err
        return json.loads((work / "demo-show" / "plan.json").read_text()), err

    written, _ = build("written", lambda text: text)
    short, err = build("short", lambda text: text.replace(",AES50-A ", ",A"))

    def patches(plan):
        return {ch["name"]: ch["patch"] for ch in plan["channels"]}

    assert patches(short) == patches(written)
    assert "NOTE " in err and "read as AES50 stage-box sockets" in err and \
        "Kick 'A1' as AES50-A 1" in err
    codes = [f["code"] for f in short["meta"]["build_findings"]]
    assert "input-list.patch-shorthand" in codes
