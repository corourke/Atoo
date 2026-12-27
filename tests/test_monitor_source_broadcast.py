"""An earlier change, items 1 and 2 (Church desk capture): a Matrix the desk's phones listen to is not
warned as reaching nothing, and a channel sent only to a broadcast mix is said at INFO.

The desk is the frozen church snapshot (`tests/fixtures/church-full-2026-10-24.snap`, the same
full-size WING: its monitor 1 listens to Matrix 4 "Main PFl", monitor 2 to Main 1, and ch 40
"Crowd" goes only to "Broadcast Mix"). Every other plan is built in the test; nothing under
`examples/` is read.
"""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from atoo import apply, capture, plan_schema, verify_plan
from atoo.snapshot import load_snapshot
from test_amend import applied_plan

FIXTURES = Path(__file__).parent / "fixtures"
CHURCH = FIXTURES / "church-full-2026-10-24.snap"


@pytest.fixture(scope="module")
def church() -> capture.Capture:
    state = capture.state_from_snap(load_snapshot(CHURCH), "wing-full")
    return capture.capture_desk(state, console_model="wing-full", made_from="snap",
                                captured="2026-10-24", snapshot="captures/church.snap")


def _findings(plan: dict, *codes: str) -> list:
    found = verify_plan.verify_plan(plan, console_model="wing-full").findings
    return [f for f in found if f.code in codes]


# ---- item 1: the monitor source ---------------------------------------------------------------

def test_a_capture_records_what_each_monitor_listens_to(church):
    assert church.plan["monitors"] == {"1": "MTX.4", "2": "MAIN.1"}
    assert "Monitor 1 (the phones) listens to Matrix 4 'Main PFl': an outputs.csv row." in (
        church.notes)
    assert "Monitor 2 (the monitor speakers) listens to Main 1 'Main': an outputs.csv row." in (
        church.notes)
    # The plan schema takes it: verify finds no shape error about it.
    errors = verify_plan.verify_plan(church.plan, console_model="wing-full").errors
    assert not [f for f in errors if "monitors" in f.message or "monitors" in (f.where or "")]


def test_the_phones_matrix_is_said_at_info_not_warned(church):
    found = _findings(church.plan, "output.no-patch", "output.monitor-source")
    assert [(f.severity.value, f.code, f.where) for f in found] == [
        ("note", "output.monitor-source", "outputs[Main PFl]")]
    assert found[0].message == ("Matrix 4 'Main PFl' is the source of the desk's monitor 1 "
                                "(the phones), so it needs no socket")


def test_a_matrix_no_monitor_listens_to_keeps_the_warning(church):
    plan = copy.deepcopy(church.plan)
    keys = plan["outputs"]["KEYS IEM"]
    keys["patch"], keys["patches"] = None, []
    found = _findings(plan, "output.no-patch", "output.monitor-source")
    assert ("warning", "output.no-patch", "outputs[KEYS IEM]") in [
        (f.severity.value, f.code, f.where) for f in found]


def test_apply_puts_each_monitor_back_on_its_source(church):
    targets, _warnings = apply._build_write_targets(church.plan, True)
    monitors = {t.address: t.compute_value(None) for t in targets
                if t.address.startswith("/cfg/mon/")}
    assert monitors == {"/cfg/mon/1/src": "MTX.4", "/cfg/mon/2/src": "MAIN.1"}


def test_a_live_capture_asks_each_monitor_what_it_listens_to():
    asked = {address for address, _kind in capture.capture_extra_addresses()}
    assert {"/cfg/mon/1/src", "/cfg/mon/2/src"} <= asked


def test_a_build_carries_a_stated_monitor_source_through():
    """A reply that states it on the Matrix (the conventions said "Matrix 1 is the headphone
    feed") has it in the plan's `monitors`, with the index the Matrix is given,
    and the prompt tells the model the field exists."""
    from test_instructed_channels import _expand_sixpiece, _sixpiece_reply

    reply = _sixpiece_reply(without_second_pair_row_sends=True)
    matrix = next(o for o in reply["outputs"] if o.get("kind") == "matrix")
    matrix["monitor_source"] = [1]
    matrix.pop("index", None)
    _expand_sixpiece(reply)
    assert reply["monitors"] == {"1": "MTX.1"}
    assert "monitor_source" not in reply["outputs"]["Matrix 1"]
    assert "monitor_source" in plan_schema.schema_section()
    from atoo.schema_check import validate

    assert not [v for v in validate(reply, plan_schema.PLAN_SCHEMA) if "monitor" in v]


# ---- item 2: a channel for the broadcast mix --------------------------------------------------

def test_a_channel_sent_only_to_the_broadcast_mix_is_said_at_info(church):
    found = _findings(church.plan, "routing.channel-misses-main", "routing.broadcast-only")
    crowd = [f for f in found if f.where == "channels[Crowd]"]
    assert [(f.severity.value, f.code) for f in crowd] == [("info", "routing.broadcast-only")]
    assert crowd[0].message.startswith(
        "ch 40 'Crowd' is not in the front-of-house mix; it goes to 'Broadcast Mix' "
        "(AUX 5-6, LCL 3-4, USB 47-48)")


def _wedge_only_vocal(bus_name: str, *, socket: bool = True) -> dict:
    """The applied show with a new bus `bus_name` (on LCL 5 when `socket`), and ch 13 'F VOX 1'
    sent to it alone -- off the Main, out of every other bus."""
    plan = applied_plan()
    destination = {"type": "dedicated_output", "label": bus_name,
                   "patch": {"group": "LCL", "sockets": [5], "stated": True}} if socket else None
    plan["busses"][bus_name] = {"mono": True, "destination": destination,
                                "destinations": [destination] if destination else [],
                                "description": None}
    vocal = next(c for c in plan["channels"] if c["name"] == "F VOX 1")
    vocal["main_routes"] = []
    vocal["bus_sends"] = [{"bus": bus_name, "mode": "post", "level_db": 0.0}]
    vocal["matrix_sends"] = []
    return plan


@pytest.mark.parametrize("bus", ["Livestream", "Stream Mix", "Record L/R", "Video Feed",
                                 "BROADCAST"])
def test_a_bus_named_for_a_feed_and_reaching_a_socket_is_info(bus):
    found = _findings(_wedge_only_vocal(bus), "routing.channel-misses-main",
                      "routing.broadcast-only")
    vocal = [f for f in found if f.where == "channels[F VOX 1]"]
    assert [(f.severity.value, f.code) for f in vocal] == [("info", "routing.broadcast-only")]
    assert f"it goes to '{bus}' (LCL 5)" in vocal[0].message


@pytest.mark.parametrize("bus, socket", [("Wedge 5", True), ("Recorder", True),
                                         ("Broadcast", False)])
def test_anything_else_stays_a_warning_and_its_fix_names_only_what_exists(bus, socket):
    """A vocal sent only to wedges is the case the rule catches; a name that only contains a
    feed's word, or a feed bus that reaches no socket, is not a feed."""
    found = _findings(_wedge_only_vocal(bus, socket=socket), "routing.channel-misses-main",
                      "routing.broadcast-only")
    vocal = [f for f in found if f.where == "channels[F VOX 1]"]
    assert [(f.severity.value, f.code) for f in vocal] == [
        ("warning", "routing.channel-misses-main")]
    assert "confirm" not in vocal[0].fix
    assert vocal[0].fix.startswith("route it to a Main or send it into a bus that feeds one; ")
