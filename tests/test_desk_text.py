"""A name with letters the desk cannot hold is written with
plain ones ("Café" as "Cafe"), said at NOTE, and the plan's name and the
desk's are one name from then on.

The WING's OSC strings are ASCII. Atoo used to send "Café" as "Caf?",
read back "Caf?", and call it a mismatch on every apply and every preview.
The desk here is the Demo's rig on a real UDP socket.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from atoo import desk_text
from atoo.amend import _is_ours_or_blank
from atoo.apply import _values_equal, apply_plan
from atoo.audit import ConsoleState
from atoo.console import WingConsole, encode_string
from atoo.demo_desk import demo_rig_values
from atoo.watch_conditions import _resolve_channel_base
from tests.snap_desk import SnapDesk
from tests.udp_desk import UdpDesk

FIXTURES = Path(__file__).parent / "fixtures"
DEMO_PLAN = json.loads((FIXTURES / "demo-preview" / "plan.json").read_text())
NAMES = {1: "Café", 2: "Grüße", 3: "Ølstad"}
ON_THE_DESK = {1: "Cafe", 2: "Grusse", 3: "Olstad"}


def _plan() -> dict:
    plan = copy.deepcopy(DEMO_PLAN)
    for channel in plan["channels"]:
        if channel["channel"] in NAMES and (channel.get("bank") or "ch") == "ch":
            channel["name"] = NAMES[channel["channel"]]
    return plan


@pytest.mark.parametrize("typed,written", [
    ("Café", "Cafe"), ("Grüße", "Grusse"), ("Ølstad", "Olstad"), ("Señor Vx", "Senor Vx"),
    ("Łódź", "Lodz"), ("“Lead” – Vox", '"Lead" - Vox'), ("Kick", "Kick"), ("漢字", "??"),
])
def test_a_name_is_spelled_with_the_letters_the_desk_holds(typed, written):
    assert desk_text.for_desk(typed) == written
    assert encode_string(typed) == encode_string(written)


def test_an_apply_writes_plain_letters_reads_them_back_and_says_so_once():
    with UdpDesk(SnapDesk(demo_rig_values())) as desk:
        console = WingConsole("127.0.0.1", port=desk.port, timeout=0.5)
        try:
            result = apply_plan(_plan(), console, dry_run=False, full_apply=True)
            again = apply_plan(_plan(), console, dry_run=True, full_apply=True)
        finally:
            console.close()
        held = {n: desk.desk.values.get(f"/ch/{n}/name") for n in NAMES}

    assert not result.aborted
    assert held == ON_THE_DESK
    names = {r.address: r for r in result.writes if r.address in
             {f"/ch/{n}/name" for n in NAMES}}
    assert {r.intended_value for r in names.values()} == set(ON_THE_DESK.values())
    assert all(r.status not in ("mismatch", "unreadable") for r in names.values()), \
        [(r.address, r.status, r.readback_value) for r in names.values()]
    [note] = [w for w in result.warnings if "written with plain letters" in w]
    assert note.startswith("NOTE 3 name(s) written with plain letters for the desk")
    for n, typed in NAMES.items():
        assert f"{typed!r} as {ON_THE_DESK[n]!r}" in note
    assert "?" not in note.split("only those:")[1].split(". The plan")[0].replace("'", "")

    # The next preview finds every name already there: no name changes again.
    changing = [r.address for r in again.writes if r.would_change]
    assert not [a for a in changing if a.endswith("/name")], changing
    assert changing == []


def test_the_desk_and_the_plan_compare_as_one_name():
    assert _values_equal("s", "Cafe", "Café", "/ch/1/name")
    assert not _values_equal("s", "Cafe", "Cafes", "/ch/1/name")
    # A strip the plan named "Café" is ours to return to free.
    assert _is_ours_or_blank("Cafe", "Café")
    # A watch condition on "Café" finds the desk's "Cafe".
    state = ConsoleState({"/ch/1/name": "Cafe", "/ch/2/name": "Kick"}, console_model="wing-compact")
    assert _resolve_channel_base(state, "Café") == "/ch/1"
