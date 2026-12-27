"""plan.json says how it was made, and Rebuild Plan says what it discards.

`meta.made_from` is `desk` or `snap` on a capture and `built` on every
build; Save keeps it, so a captured show stays captured until Rebuild Plan
flips it. The product goes by the field; a plan whose send levels say the
other thing is a verify warning. On a captured show Rebuild Plan names, by
strip, the facts only the plan holds, and Capture notes a channel's
inserted effects and how to keep them. The show is the church desk's
frozen capture (tests/fixtures) and the suite's frozen built plan, changed
in the test; nothing reads `examples/`.
"""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from atoo import capture, inferred, made_from
from atoo.snapshot import load_snapshot
from atoo.verify_plan import verify_plan
from test_amend import applied_plan

from conftest import require_fastapi_testclient  # noqa: E402

fastapi_testclient = require_fastapi_testclient()

CHURCH = Path(__file__).parent / "fixtures" / "church-full-2026-10-24.snap"


@pytest.fixture(scope="module")
def church() -> capture.Capture:
    state = capture.state_from_snap(load_snapshot(str(CHURCH)), "wing-full")
    return capture.capture_desk(state, console_model="wing-full", made_from="snap",
                                captured="2026-10-24", snapshot="captures/church.snap")


def _built() -> dict:
    return made_from.mark_built(applied_plan())


# --- the field ---------------------------------------------------------------

def test_the_field_decides_captured_or_built(church):
    assert made_from.made_from(church.plan) == "snap" and made_from.is_captured(church.plan)
    assert made_from.made_from(_built()) == "built" and not made_from.is_captured(_built())
    # A plan that does not say predates the field: read as built.
    assert made_from.made_from(applied_plan()) is None
    assert not made_from.is_captured(applied_plan())
    assert inferred.plan_states_the_mix(_built()) and not inferred.plan_states_the_mix(church.plan)


# --- the inference, kept as a check ---------------------------------------

def _codes(plan: dict) -> list[str]:
    return [f.code for f in verify_plan(plan, console_model=(plan.get("meta") or {})
                                        .get("console_model") or "wing-compact").findings]


def test_field_and_contents_that_agree_say_nothing(church):
    assert made_from.disagreement(church.plan) is None
    assert made_from.disagreement(_built()) is None
    assert "plan.made-from-disagrees" not in _codes(_built())


def test_a_built_plan_that_states_no_send_level_is_warned_about():
    plan = _built()
    for ch in plan["channels"]:
        for send in ch.get("bus_sends") or []:
            send["level_db"] = None
    said = made_from.disagreement(plan)
    assert said.startswith("plan.json says it was built (meta.made_from 'built'), but none of")
    assert "It is treated as built, as it says" in said
    found = [f for f in verify_plan(plan, console_model="wing-compact").findings
             if f.code == "plan.made-from-disagrees"]
    assert [f.severity.value for f in found] == ["warning"]


def test_a_captured_plan_that_states_every_send_level_is_warned_about():
    plan = applied_plan()
    plan.setdefault("meta", {})["made_from"] = "desk"
    said = made_from.disagreement(plan)
    assert said.startswith("plan.json says it was captured from the desk (meta.made_from "
                           "'desk'), but it states a level on every one of its")
    assert "It is treated as captured, as it says" in said


def test_a_captured_plan_a_patch_added_one_send_level_to_still_reads_captured(church):
    plan = copy.deepcopy(church.plan)
    send = next(s for ch in plan["channels"] for s in ch.get("bus_sends") or [])
    send["level_db"] = -10.0
    assert made_from.disagreement(plan) is None


def test_a_plan_with_no_sends_cannot_tell():
    plan = _built()
    for ch in plan["channels"]:
        ch["bus_sends"] = []
    assert made_from.disagreement(plan) is None


# --- what Rebuild Plan discards -------------------------------------------

def test_a_captured_plan_names_what_a_rebuild_discards_by_strip(church):
    kinds = {d["what"]: d["strips"] for d in made_from.discards(church.plan)}
    assert list(kinds)[0] == "a channel's inserted effects"
    assert "Ch 17 Pastor: GEQ (FX9)" in kinds["a channel's inserted effects"]
    assert "Vocals 1" in kinds["DCA numbers"] and "ALL 8" in kinds["mute-group numbers"]
    assert "Ch 9 Kick" in kinds["the colors the desk had"]
    lines = made_from.discards_lines(church.plan, limit=2)
    assert lines[0].startswith("A channel's inserted effects: Ch 4 Acoustic: BODY (FX15), "
                               "C5-CMB (FX8); Ch 17 Pastor: GEQ (FX9); and 4 more.")


def test_a_built_plan_discards_nothing():
    """Its facts came from the conventions, and a rebuild derives them again."""
    assert made_from.discards(_built()) == []


def test_descriptions_are_named(church):
    plan = copy.deepcopy(church.plan)
    assert "descriptions" not in [d["what"] for d in made_from.discards(plan)]
    name = next(iter(plan["busses"]))
    plan["busses"][name]["description"] = "the band's mix"
    assert {"what": "descriptions", "strips": [name]} in made_from.discards(plan)


# --- Capture notes a channel's inserts ------------------------------------

def test_capture_notes_a_channels_inserts_in_its_row_and_its_report(church):
    row = next(r for r in church.input_rows if r["name"] == "Pastor")
    assert row["notes"] == "Inserts: GEQ (FX9, preins). A preset that carries them keeps them."
    [note] = [n for n in church.notes if "insert effects" in n]
    assert note.startswith("6 channel(s) insert effects, which no input.csv column holds: "
                           "Acoustic: BODY (FX15), C5-CMB (FX8); Pastor: GEQ (FX9);")
    assert "Rebuild Plan replaces it" in note
    assert "save a preset on the desk that carries it and name that preset in the row's " \
           "preset column" in note
    assert "fx" not in church.input_rows[0]


# --- Save keeps the field; the page gets the discards --------------------

@pytest.fixture
def served(tmp_path, church):
    from atoo.webui import create_app

    directory = tmp_path / "church"
    capture.write_bundle(copy.deepcopy(church), directory, evidence_name="church.snap",
                         evidence=b"{}")
    with fastapi_testclient.TestClient(create_app(initial_bundle=str(directory))) as c:
        c.directory = directory
        yield c


def test_a_save_leaves_a_captured_plan_captured(served):
    import json

    sheet = served.get("/api/build/outputs-sheet").json()["outputs_sheet"]
    rows = [dict(r, output={"LCL 1": "AUX 1"}.get(r["output"], r["output"]))
            for r in sheet["rows"]]
    r = served.post("/api/build/outputs-sheet/save", json={
        "expected_sha256": sheet["sha256"], "expected_bundle": str(served.directory),
        "rows": rows})
    assert r.status_code == 200, r.text
    plan = json.loads((served.directory / "plan.json").read_text())
    assert plan["meta"]["made_from"] == "snap"


def test_the_build_payload_carries_what_a_rebuild_discards(served):
    discards = served.get("/api/build/sources").json()["rebuild_discards"]
    assert discards[0].startswith("A channel's inserted effects: Ch 4 Acoustic")
