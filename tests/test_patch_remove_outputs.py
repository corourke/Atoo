"""A change that takes output sockets away ("Remove all the AES50-A outputs").

The desk session's change wrote nothing: each socket taken off an object was "left exactly as the
desk has it", and the edits of an object's first socket and of its socket list, taken one at a
time, moved no address. Every plan here is built in the test (`test_amend.applied_plan`, with the
sockets this needs added); no show under examples/ is read.
"""

from __future__ import annotations

import copy

import pytest

from atoo import amend, patch
from test_amend import applied_plan, occupancy

MODELS = ["wing-compact", "wing-full", "wing-rack"]


def _plan() -> dict:
    """A show whose Matrix 1 goes out on LCL 7-8 and AES50-A 1-2, and whose MON1 goes out on LCL 1
    and AES50-A 3: one object, two places, as a captured desk often has it."""
    plan = applied_plan()
    m1 = plan["outputs"]["Matrix 1"]
    m1.pop("socket", None)
    m1["patch"] = {"group": "LCL", "sockets": [7, 8], "stated": True}
    m1["patches"] = [{"group": "LCL", "sockets": [7, 8], "stated": True},
                     {"group": "A", "sockets": [1, 2], "stated": True}]
    mon = {"type": "dedicated_output", "label": "MON1",
           "patch": {"group": "LCL", "sockets": [1], "stated": True},
           "patches": [{"group": "LCL", "sockets": [1], "stated": True},
                       {"group": "A", "sockets": [3], "stated": True}]}
    plan["busses"]["MON1"]["destination"] = mon
    plan["busses"]["MON1"]["destinations"] = [copy.deepcopy(mon)]
    return plan


def _writes(modify: list[dict], model: str = "wing-compact", text: str = "Remove the AES50-A outputs",
            plan: dict | None = None):
    change_set = patch.empty_change_set(text)
    change_set["modify"] = modify
    amendment, _merge = patch.plan_patch(plan or _plan(), patch.validate_change_set(change_set), occupancy(),
                                         console_model=model, text=text)
    assert not amendment.blocked, [c.line() for c in amendment.blocked]
    targets = amend.amendment_targets(amendment)
    return amendment, {t.address: t.compute_value("") for t in targets.to_write}


def _matrix_without_a(**extra) -> dict:
    return {"object": "output", "name": "Matrix 1", "change": "AES50-A taken off", "fields": {
        "patch": {"group": "LCL", "sockets": [7, 8]},
        "patches": [{"group": "LCL", "sockets": [7, 8]}], **extra}}


def _mon_without_a() -> dict:
    only_lcl = {"type": "dedicated_output", "label": "MON1", "patch": {"group": "LCL", "sockets": [1]},
                "patches": [{"group": "LCL", "sockets": [1]}]}
    return {"object": "bus", "name": "MON1", "change": "AES50-A taken off",
            "fields": {"destination": only_lcl, "destinations": [copy.deepcopy(only_lcl)]}}


@pytest.mark.parametrize("model", MODELS)
def test_a_socket_taken_off_an_output_is_switched_off_on_the_desk_and_the_others_are_not_touched(model):
    amendment, writes = _writes([_matrix_without_a()], model)
    assert writes["/io/out/A/1/grp"] == "OFF" and writes["/io/out/A/2/grp"] == "OFF"
    assert not any(a.startswith("/io/out/LCL/") for a in writes)          # LCL 7-8 stay as they are
    assert not [i for i in amendment.infos if "left exactly as the desk has it" in i and "/io/out/A/" in i]


@pytest.mark.parametrize("model", MODELS)
def test_a_socket_taken_off_a_bus_is_switched_off(model):
    _amendment, writes = _writes([_mon_without_a()], model)
    assert writes["/io/out/A/3/grp"] == "OFF"
    assert not any(a.startswith("/io/out/LCL/") for a in writes)


def test_the_first_socket_and_the_list_are_one_move_so_emptying_both_writes_and_is_not_said_to_write_nothing():
    """`patch` -> none and `patches` -> []: each alone moves no address while the other still states
    the sockets; together they take both off."""
    gone = {"object": "output", "name": "Matrix 1", "change": "all outputs taken off",
            "fields": {"patch": None, "patches": []}}
    amendment, writes = _writes([gone])
    assert {a for a, v in writes.items() if a.endswith("/grp")} == {
        "/io/out/LCL/7/grp", "/io/out/LCL/8/grp", "/io/out/A/1/grp", "/io/out/A/2/grp"}
    assert all(writes[a] == "OFF" for a in writes if a.endswith("/grp"))
    assert not [i for i in amendment.infos if "no console address carries it" in i]


def test_a_socket_another_object_of_the_same_change_takes_is_not_switched_off():
    """Matrix 1 gives up AES50-A 1-2 and MON1 asks for AES50-A 1. MON1's write is withheld, as for
    any socket another output of the plan on the desk holds, so AES50-A 1 is left as the desk has
    it: never switched OFF under the object the change gives it to."""
    to_a1 = {"type": "dedicated_output", "label": "MON1", "patch": {"group": "A", "sockets": [1]},
             "patches": [{"group": "A", "sockets": [1]}]}
    mon = {"object": "bus", "name": "MON1", "change": "to AES50-A 1",
           "fields": {"destination": to_a1, "destinations": [copy.deepcopy(to_a1)]}}
    amendment, writes = _writes([_matrix_without_a(), mon], text="Move MON1 to AES50-A 1")
    assert "/io/out/A/1/grp" not in writes
    assert writes["/io/out/A/2/grp"] == "OFF"
    assert any("/io/out/A/1 (which another output of the plan on the desk also uses)" in w
               for w in amendment.warnings)


def test_a_local_output_taken_off_is_switched_off_not_returned_to_the_main_mix():
    """A WING's initialized local outputs carry the Main mix: removing one must not."""
    gone = {"object": "output", "name": "Matrix 1", "change": "LCL taken off", "fields": {
        "patch": {"group": "A", "sockets": [1, 2]}, "patches": [{"group": "A", "sockets": [1, 2]}]}}
    _amendment, writes = _writes([gone], text="Remove the local outputs of Matrix 1")
    assert writes["/io/out/LCL/7/grp"] == "OFF" and writes["/io/out/LCL/8/grp"] == "OFF"


# -- a "remove" takes sockets away and gives none --------------------------------------------------

def _mon_to(*clauses) -> dict:
    to = {"type": "dedicated_output", "label": "MON1", "patch": dict(clauses[0]), "patches": [dict(c) for c in clauses]}
    return {"object": "bus", "name": "MON1", "change": "as compiled",
            "fields": {"destination": to, "destinations": [copy.deepcopy(to)]}}


def test_a_removal_that_compiled_to_a_new_socket_leaves_the_new_socket_off_and_says_so():
    """"Remove the AES50-A outputs", compiled as MON1 on StageConnect 9 (a socket it never had):
    AES50-A 3 is taken off, and SC 9 is not added."""
    amendment, writes = _writes([_mon_to({"group": "LCL", "sockets": [1]}, {"group": "SC", "sockets": [9]})],
                                text="Remove all the AES50-A outputs")
    assert writes["/io/out/A/3/grp"] == "OFF"
    assert not any(a.startswith("/io/out/SC/") for a in writes)
    assert ("bus 'MON1': the change asks only to remove, so SC 9, which the compiled change would have "
            "added, is left off") in amendment.infos


def test_a_removal_that_leaves_the_sockets_the_object_already_had_is_carried_out_as_compiled():
    """The desk session's own case: MON1 went out on AES50-A and on another socket already; taking
    the AES50-A one off leaves the other, which is not a new socket."""
    amendment, writes = _writes([_mon_without_a()], text="Remove all the AES50-A outputs")
    assert writes["/io/out/A/3/grp"] == "OFF"
    assert not [i for i in amendment.infos if "asks only to remove" in i]


def test_a_request_that_also_puts_something_somewhere_is_not_held_to_removal():
    amendment, writes = _writes([_mon_to({"group": "LCL", "sockets": [1]}, {"group": "SC", "sockets": [9]})],
                                text="Remove MON1's AES50-A output and send it to StageConnect 9 instead")
    assert writes["/io/out/SC/9/grp"] == "BUS"
    assert not [i for i in amendment.infos if "asks only to remove" in i]


# -- what the review says first --------------------------------------------------------------------

def test_the_summary_is_one_line_per_object_in_words_with_no_json():
    gone = {"object": "output", "name": "Matrix 1", "change": "all taken off",
            "fields": {"patch": None, "patches": []}}
    amendment, _writes_ = _writes([gone, _mon_without_a()])
    lines = amend.plain_summary(amendment)
    assert lines == [
        "output 'Matrix 1': out on LCL 7-8, AES50-A 1-2 -> none (LCL 7-8, AES50-A 1-2 off), "
        "and it stays, with no output",
        "bus 'MON1': out on LCL 1, AES50-A 3 -> LCL 1 (AES50-A 3 off)"]
    assert not any(ch in line for line in lines for ch in "{}[]\"")


def test_an_edit_that_changes_nothing_a_reader_sees_is_not_a_line_of_its_own():
    """The first socket written again as it was (only its "stated" mark gone) is no change: the
    object's line is about its sockets, once."""
    amendment, _writes_ = _writes([_matrix_without_a()])
    assert amend.plain_summary(amendment) == [
        "output 'Matrix 1': out on LCL 7-8, AES50-A 1-2 -> LCL 7-8 (AES50-A 1-2 off)"]
    assert "patch LCL 7+8 -> LCL 7+8" not in amendment.summary()


def test_the_patch_box_has_its_own_preview_button_and_step_two_has_none_in_patch_mode():
    """An earlier change, over the served assets: the button sits with the change it previews,
    and step 2's Preview is hidden while Patch mode is on."""
    from atoo.webui import create_app
    from conftest import require_fastapi_testclient
    client = require_fastapi_testclient().TestClient(create_app())
    html = client.get("/").text
    box = html[html.index('id="patch-change-text"'):html.index('id="apply-step-2"')]
    assert 'id="patch-run-btn"' in box and 'id="patch-run-reason"' in box
    js = client.get("/static/apply.js").text
    assert "previewBtn.hidden = amending;" in js
    assert 'patchRunBtn.addEventListener("click", () => start(false));' in js
