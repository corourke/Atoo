"""Build Changes: the conventions applied to the rows a Save
placed and no build has worked, and to nothing else.

The show is the church desk's frozen capture (tests/fixtures) with two choir
mics and a choir wedge saved onto it by the page's own Save path; the model
is a scripted change set. Nothing reads `examples/`.
"""

from __future__ import annotations

import copy
import json

import pytest

from conftest import require_fastapi_testclient  # noqa: E402

from atoo import build_changes, bundle, patch, save, source_edit
from atoo.ai_provider import FakeProvider

INPUT_COLUMNS = ["channel", "patch", "name", "category", "type", "model", "phantom", "dca",
                 "mute_group", "notes"]
WEDGE = "Bus 7,Choir Wedge,monitor,mono,Choir 1;Choir 2;Pastor,pre,MOD 38,,,,,,"


def _table(text: str) -> list[dict]:
    return [{"line": i, "values": dict(r.values)}
            for i, r in enumerate(source_edit.read_records(text)[1])]


def _saved_show(tmp_path):
    """The church capture, with CH 27 'Choir 1', CH 39 'Choir 2' and Bus 7
    'Choir Wedge' added by Save: saved, not built."""
    from test_sheet_tables_dom import _church

    directory = _church(tmp_path)
    show = bundle.load(directory)
    rows = _table((directory / "input.csv").read_text())
    count = len(rows)
    for number, socket, name in ((27, "AES50-A 29", "Choir 1"), (39, "AES50-A 30", "Choir 2")):
        rows.append({"line": None, "values": dict(zip(INPUT_COLUMNS, [
            str(number), socket, name, "Vocals", "Mic", "", "TRUE", "", "", ""]))})
    plan = json.loads((directory / "plan.json").read_text())
    saved = save.save_input_list(show, plan, rows, record_count=count)
    assert not saved.refused, saved.message
    text = (directory / "busses.csv").read_text()
    columns = text.splitlines()[0].split(",")
    rows = _table(text)
    count = len(rows)
    rows.append({"line": None, "values": dict(zip(columns, WEDGE.split(",")))})
    plan = json.loads((directory / "plan.json").read_text())
    saved = save.save_bus_sheet(show, plan, rows, record_count=count)
    assert not saved.refused, saved.message
    return directory


def _modify(obj, name, fields):
    return {"object": obj, "name": name, "change": "the conventions", "fields": fields}


def _change_set():
    """What a model would compile: each saved row edited by name."""
    cs = patch.empty_change_set("Build Changes")
    for name in ("Choir 1", "Choir 2"):
        cs["modify"].append(_modify("channel", name, {
            "color": "Green", "dca": ["Vocals"], "mute_group": ["VOCAL", "ALL"],
            "processing.hpf_hz": 120,
            "bus_sends": [{"bus": "Choir Wedge", "mode": "pre", "level_db": None},
                          {"bus": "VOCALS", "mode": "post", "level_db": None},
                          {"bus": "Reverb", "mode": "post", "level_db": None}]}))
    cs["modify"].append(_modify("bus", "Choir Wedge", {"color": "Yellow",
                                                         "description": "Choir wedge"}))
    cs["notes"] = ["Vocals are green, and every vocal goes to the vocal bus and the vocal reverb"]
    return cs


def _plan(directory):
    return json.loads((directory / "plan.json").read_text())


def test_the_rows_a_save_placed_are_saved_not_built(tmp_path):
    rows = build_changes.saved_rows(_plan(_saved_show(tmp_path)))
    assert [(r.collection, r.label, r.sheet) for r in rows] == [
        ("channels", "CH 27 Choir 1", "input.csv"), ("channels", "CH 39 Choir 2", "input.csv"),
        ("busses", "BUS 7 Choir Wedge", "busses.csv")]
    assert rows[0].says.startswith("AES50-A 29;")
    words = build_changes.change_words(rows)
    for label in ("CH 27 Choir 1", "CH 39 Choir 2", "BUS 7 Choir Wedge"):
        assert label in words
    assert "to nothing else" in words and "Do not drop, rename, renumber or re-patch" in words


def test_a_built_plan_has_no_saved_rows(tmp_path):
    from test_sheet_tables_dom import _church

    assert build_changes.saved_rows(_plan(_church(tmp_path))) == []


def test_the_rows_are_compiled_through_the_patch_engine(tmp_path):
    directory = _saved_show(tmp_path)
    plan = _plan(directory)
    rows = build_changes.saved_rows(plan)
    provider = FakeProvider(response=json.dumps(_change_set()))
    change_set, text = build_changes.compile_rows(plan, rows, provider=provider,
                                                  console_model="wing-full",
                                                  conventions="Choir mics are vocals.",
                                                  conventions_name="house.md")
    assert len(provider.calls) == 1 and provider.labels == ["change"]
    system, user = provider.calls[0]
    assert "Choir mics are vocals." in user and text.strip() in user
    assert [m["name"] for m in change_set["modify"]] == ["Choir 1", "Choir 2", "Choir Wedge"]


def test_nothing_saved_is_nothing_to_build(tmp_path):
    from test_sheet_tables_dom import _church

    with pytest.raises(build_changes.BuildChangesError, match="nothing|every row"):
        build_changes.compile_rows(_plan(_church(tmp_path)), [], provider=FakeProvider(),
                                   console_model="wing-full")


def test_the_preview_has_its_four_parts_and_keep_writes_them(tmp_path):
    directory = _saved_show(tmp_path)
    plan = _plan(directory)
    rows = build_changes.saved_rows(plan)
    before = {name: (directory / name).read_text() for name in ("input.csv", "busses.csv",
                                                                 "plan.json")}
    result = build_changes.preview(directory, plan, rows, _change_set())
    assert not result.refused, result.refusals
    # 2. What the conventions add, rows with the same values grouped.
    choir = next(g for g in result.added if "CH 27 Choir 1" in g["labels"])
    assert choir["labels"] == ["CH 27 Choir 1", "CH 39 Choir 2"]
    assert "DCA +Vocals" in choir["values"] and "color Green" in choir["values"]
    assert any("model said" in n and "vocal reverb" in n for n in result.notes)
    # 3. Spillover: what the rows now send to or belong to.
    spill = {s["label"]: s["text"] for s in result.spillover}
    assert spill["BUS 3 VOCALS"] == "sources + Choir 1, Choir 2"
    assert spill["DCA 1 Vocals"] == "members + Choir 1, Choir 2"
    assert spill["MGRP 2 VOCAL"] == "members + Choir 1, Choir 2"
    # 4. What it writes: plan.json, and the filled sheet cells that follow.
    assert result.plan_lines == ["3 changed: CH 27 Choir 1, CH 39 Choir 2, BUS 7 Choir Wedge"]
    assert result.sheet_lines["busses.csv"][0].startswith("Bus 3 sources ")
    assert "input.csv" not in result.sheet_lines
    assert result.preflight["error"] == 0
    # A preview writes nothing.
    assert {n: (directory / n).read_text() for n in before} == before

    written, changed = build_changes.keep(directory, result)
    assert written == ["busses.csv", "plan.json"]
    # The plan as written verifies clean, its keep notes included (a note's
    # `patch` source was refused by the schema until this issue).
    from atoo import verify_plan
    assert verify_plan.verify_plan(_plan(directory)).errors == []
    assert changed and "3 strips" in changed[0]
    kept = _plan(directory)
    choir1 = next(c for c in kept["channels"] if c["name"] == "Choir 1")
    assert choir1["dca"] == ["Vocals"] and choir1["color"] == "Green"
    assert choir1["provenance"]["channel"].endswith(build_changes.BUILT)
    # Built now: nothing left to build, and Back out has the plan it replaced.
    assert build_changes.saved_rows(kept) == []
    assert json.loads((directory / "plan.previous.json").read_text()) == json.loads(
        before["plan.json"])
    # A filled cell followed; a blank one stayed blank (the maintainer's default).
    bus3 = next(r for r in (directory / "busses.csv").read_text().splitlines()
                if r.startswith("Bus 3,"))
    assert "MIC5;Choir 1;Choir 2" in bus3
    assert (directory / "input.csv").read_text() == before["input.csv"]


def test_a_move_outside_the_saved_rows_refuses_the_whole_change(tmp_path):
    directory = _saved_show(tmp_path)
    plan = _plan(directory)
    rows = build_changes.saved_rows(plan)
    change_set = _change_set()
    change_set["modify"].append(_modify("dca", "Vocals", {"index": 12}))
    result = build_changes.preview(directory, plan, rows, change_set)
    assert result.refused and result.keeping is None
    assert len(result.refusals) == 1
    refusal = result.refusals[0]
    assert "'Vocals' from DCA 1 to DCA 12" in refusal
    assert "MIC1 Lead" in refusal and "None of them is on a row you saved" in refusal
    assert result.ways_out == [
        "To keep 'Vocals' on DCA 1: fill the saved rows' dca cells with Vocals and Save, then "
        "Build Changes again.", "To change it as the conventions say: Rebuild Plan."]
    with pytest.raises(build_changes.BuildChangesError):
        build_changes.keep(directory, result)


def test_a_row_you_did_not_save_is_never_rebuilt(tmp_path):
    directory = _saved_show(tmp_path)
    plan = _plan(directory)
    change_set = _change_set()
    change_set["modify"].append(_modify("channel", "MIC2", {"color": "Red"}))
    result = build_changes.preview(directory, plan, build_changes.saved_rows(plan), change_set)
    assert result.refused
    assert result.refusals == [
        "CH 20 MIC2 would change: color (none) -> Red. It is not a row you saved, and Build "
        "Changes never rebuilds one you did not."]
    assert result.ways_out[0].startswith("To leave CH 20 MIC2 as it is:")


def test_an_object_gaining_something_is_spillover_not_a_refusal():
    plan = {"channels": [{"channel": 1, "bank": "ch", "name": "Lead", "dca": [],
                          "source": {"input": "Lead"}}],
            "dcas": {"Vocals": {"index": 1}}}
    merged = copy.deepcopy(plan)
    merged["channels"][0]["dca"] = ["Vocals"]
    result = build_changes.judge(plan, merged, [])
    assert not result.refused
    assert result.spillover == [{"label": "CH 1 Lead", "text": "DCA +Vocals"}]


# ---- the page's endpoints ---------------------------------------------------

fastapi_testclient = require_fastapi_testclient()


@pytest.fixture
def served(tmp_path, monkeypatch):
    from atoo import webui

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    directory = _saved_show(tmp_path)
    provider = FakeProvider(response=json.dumps(_change_set()))
    monkeypatch.setattr(build_changes, "provider_factory", lambda: provider)
    app = webui.create_app(initial_bundle=str(directory), initial_plan=_plan(directory),
                           initial_plan_path=str(directory / "plan.json"))
    with fastapi_testclient.TestClient(app) as client:
        yield client, directory, provider


def _preview(client, directory) -> dict:
    """Start Build Changes and wait for the build runner to finish it."""
    import time

    started = client.post("/api/build/changes/preview", json={"expected_bundle": str(directory)})
    assert started.status_code == 200, started.text
    assert started.json()["command"][:2] == ["atoo", "build-changes"]
    for _ in range(200):
        status = client.get("/api/build/status").json()
        if status["state"] != "running":
            break
        time.sleep(0.05)
    return client.get("/api/build/changes").json()["preview"]


def test_the_page_lists_the_rows_previews_and_keeps(served):
    client, directory, provider = served
    listed = client.get("/api/build/changes").json()
    assert [r["label"] for r in listed["rows"]] == ["CH 27 Choir 1", "CH 39 Choir 2",
                                                    "BUS 7 Choir Wedge"]
    assert listed["model_ready"] is True and listed["preview"] is None
    body = _preview(client, directory)
    assert body["refused"] is False and body["id"]
    assert any(s["label"] == "BUS 3 VOCALS" for s in body["spillover"])
    assert any(n.startswith("conventions:") for n in body["notes"])
    assert len(provider.calls) == 1
    # A keep naming another preview is refused, and writes nothing.
    stale = client.post("/api/build/changes/keep", json={"id": "nope",
                                                         "expected_bundle": str(directory)})
    assert stale.status_code == 409
    kept = client.post("/api/build/changes/keep", json={"id": body["id"],
                                                        "expected_bundle": str(directory)})
    assert kept.status_code == 200, kept.text
    assert kept.json()["written"] == ["busses.csv", "plan.json"]
    assert kept.json()["rows"] == [] and kept.json()["preview"] is None
    # Keeping merged the recorded change set again: no second model call.
    assert len(provider.calls) == 1
    # Kept once: the same preview cannot be kept again.
    again = client.post("/api/build/changes/keep", json={"id": body["id"],
                                                         "expected_bundle": str(directory)})
    assert again.status_code == 409


def test_a_plan_changed_since_the_preview_is_not_kept(served):
    client, directory, _provider = served
    body = _preview(client, directory)
    plan = _plan(directory)
    plan["notes"] = list(plan.get("notes") or []) + [{"text": "edited elsewhere"}]
    (directory / "plan.json").write_text(json.dumps(plan))
    kept = client.post("/api/build/changes/keep", json={"id": body["id"],
                                                        "expected_bundle": str(directory)})
    assert kept.status_code == 409 and "changed after this preview" in kept.json()["error"]
    bus3 = next(r for r in (directory / "busses.csv").read_text().splitlines()
                if r.startswith("Bus 3,"))
    assert "Choir 1" not in bus3


def test_a_refused_preview_cannot_be_kept(served, monkeypatch):
    client, directory, _provider = served
    change_set = _change_set()
    change_set["modify"].append(_modify("dca", "Vocals", {"index": 12}))
    monkeypatch.setattr(build_changes, "provider_factory",
                        lambda: FakeProvider(response=json.dumps(change_set)))
    body = _preview(client, directory)
    assert body["refused"] is True and body["id"] is None
    assert body["ways_out"][-1] == "To change it as the conventions say: Rebuild Plan."
    kept = client.post("/api/build/changes/keep", json={"id": "",
                                                        "expected_bundle": str(directory)})
    assert kept.status_code == 409


def test_the_preview_can_be_stopped_as_a_build_can(served, monkeypatch):
    """A model call the engineer cannot cancel is what the build's Stop
    exists for: Build Changes runs on the build's runner, so its Stop is
    the build's, and a stopped preview writes nothing and offers nothing."""
    import threading
    import time

    from atoo.progress import current_stop_signal

    client, directory, _provider = served
    entered = threading.Event()

    class Waiting(FakeProvider):
        def complete(self, *, system, user, response_schema=None, label=""):
            entered.set()
            signal = current_stop_signal()
            while not signal.wait(0.05):
                pass
            signal.check()

    monkeypatch.setattr(build_changes, "provider_factory", lambda: Waiting())
    client.post("/api/build/changes/preview", json={"expected_bundle": str(directory)})
    assert entered.wait(10)
    assert client.get("/api/build/status").json()["state"] == "running"
    assert client.post("/api/build/stop").status_code == 200
    for _ in range(200):
        if client.get("/api/build/status").json()["state"] != "running":
            break
        time.sleep(0.05)
    assert client.get("/api/build/status").json()["state"] != "running"
    assert client.get("/api/build/changes").json()["preview"] is None


# ---- a row edited, not placed -----------------------------------------------

def _edited_show(tmp_path):
    """The church capture with MIC3's category changed from Vocals to Choir
    and its DCA cell cleared, by Save: a row already built, edited."""
    from test_sheet_tables_dom import _church

    directory = _church(tmp_path)
    rows = _table((directory / "input.csv").read_text())
    mic3 = next(r for r in rows if r["values"]["name"] == "MIC3")
    mic3["values"].update({"category": "Choir", "dca": ""})
    saved = save.save_input_list(bundle.load(directory), _plan(directory), rows,
                                 record_count=len(rows))
    assert not saved.refused, saved.message
    return directory


def test_a_row_a_save_edits_is_saved_not_built_with_its_cells(tmp_path):
    directory = _edited_show(tmp_path)
    plan = _plan(directory)
    assert plan["meta"][build_changes.EDITS_KEY] == {
        "channels:ch:21": {"sheet": "input.csv", "row": plan["meta"][build_changes.EDITS_KEY][
            "channels:ch:21"]["row"], "cells": ["category", "dca"]}}
    rows = build_changes.saved_rows(plan)
    assert [(r.label, r.edited, r.placed) for r in rows] == [
        ("CH 21 MIC3", ["category", "dca"], False)]
    words = build_changes.change_words(rows, build_changes.filled_cells(directory, plan, rows))
    assert "CH 21 MIC3" in words and "category, dca changed" in words
    assert "the sheet states" in words and "mute_group 'VOCAL;ALL'" in words


def test_an_edited_row_is_built_again_and_what_the_sheet_states_wins(tmp_path):
    directory = _edited_show(tmp_path)
    plan = _plan(directory)
    rows = build_changes.saved_rows(plan)
    change_set = patch.empty_change_set("Build Changes")
    change_set["add"]["dcas"] = {"Choir": {}}
    change_set["modify"].append(_modify("channel", "MIC3", {
        # The conventions' choir treatment: its own DCA, and -- against what
        # the sheet states -- no vocal mute group and no VOCALS send.
        "dca": ["Choir"], "mute_group": ["ALL"], "color": "Purple",
        "bus_sends": [{"bus": "Reverb", "mode": "post", "level_db": None}]}))
    result = build_changes.preview(directory, plan, rows, change_set)
    assert not result.refused, result.refusals
    spill = {s["label"]: s["text"] for s in result.spillover}
    choir = next(label for label in spill if label.endswith(" Choir"))
    assert spill[choir] == "added; members + MIC3"
    # The sheet states VOCAL;ALL and a VOCALS bus whose sources cell names
    # MIC3: both stay, and say so.
    assert any("kept the sheet's mute_group (VOCAL;ALL)" in n for n in result.notes)
    assert any("kept its send to VOCALS, which the VOCALS row's sources cell" in n
               for n in result.notes)
    build_changes.keep(directory, result)
    kept = _plan(directory)
    mic3 = next(c for c in kept["channels"] if c["name"] == "MIC3")
    assert mic3["dca"] == ["Choir"] and mic3["mute_group"] == ["VOCAL", "ALL"]
    assert any(s["bus"] == "VOCALS" for s in mic3["bus_sends"])
    assert build_changes.EDITS_KEY not in kept["meta"]
    assert build_changes.saved_rows(kept) == []
    # The cleared DCA cell stays blank: the plan holds Choir, a rebuild decides.
    row = next(line for line in (directory / "input.csv").read_text().splitlines()
               if ",MIC3," in line)
    assert row.split(",")[7] == ""


def test_a_send_no_sources_cell_states_is_the_conventions_to_change():
    """Only what a sheet states is held: a send from an earlier build's
    conventions goes when the conventions say so."""
    row = build_changes.SavedRow("channels", ("ch", 1), "CH 1 Lead", "Lead", "input.csv",
                                 "category edited", ["category"], "channels:ch:1")
    plan = {"channels": [{"channel": 1, "bank": "ch", "name": "Lead", "dca": ["Vocals"],
                          "bus_sends": [{"bus": "Vox", "mode": "post"},
                                        {"bus": "Verb", "mode": "post"}]}]}
    merged = copy.deepcopy(plan)
    merged["channels"][0]["bus_sends"] = []
    merged["channels"][0]["dca"] = ["Choir"]
    said = build_changes.hold_filled(plan, merged, [row],
                                     {"CH 1 Lead": {"dca": "Vocals", "sends": "Vox"}})
    assert merged["channels"][0]["bus_sends"] == [{"bus": "Vox", "mode": "post"}]
    assert merged["channels"][0]["dca"] == ["Vocals"]
    assert said == ["CH 1 Lead: kept the sheet's dca (Vocals); the conventions would have made "
                    "it Choir",
                    "CH 1 Lead: kept its send to Vox, which the Vox row's sources cell in "
                    "busses.csv states"]


# ---- the plan current after Keep ---------------------------------------------

def _built_and_edited(tmp_path, *, notes_too=False):
    """The church capture as a BUILT plan (a captured plan never reads Stale
    for a category), the input list recorded as the plan took it in; then
    MIC3's category edited by Save (Stale: only a build reads a category),
    and with `notes_too` MIC4's notes as well, which no Build Changes works."""
    from test_sheet_tables_dom import _church

    from atoo import conventions_ref

    directory = _church(tmp_path)
    plan = _plan(directory)
    plan["meta"]["made_from"] = "built"
    plan["meta"]["input_list"] = save.input_list_record(directory / "input.csv", directory)
    (directory / "plan.json").write_text(json.dumps(plan))
    rows = _table((directory / "input.csv").read_text())
    next(r for r in rows if r["values"]["name"] == "MIC3")["values"]["category"] = "Choir"
    if notes_too:
        next(r for r in rows if r["values"]["name"] == "MIC4")["values"]["notes"] = "spare"
    saved = save.save_input_list(bundle.load(directory), _plan(directory), rows,
                                 record_count=len(rows))
    assert not saved.refused, saved.message
    recorded = _plan(directory)["meta"]["input_list"]["sha256"]
    assert recorded != conventions_ref.file_sha256(directory / "input.csv"), "sanity: Stale"
    return directory


def _choir_change_set():
    change_set = patch.empty_change_set("Build Changes")
    change_set["modify"].append(_modify("channel", "MIC3", {"color": "Purple"}))
    return change_set


def test_keep_leaves_the_plan_current_when_the_rows_built_were_all_that_changed(tmp_path):
    from atoo import conventions_ref

    directory = _built_and_edited(tmp_path)
    plan = _plan(directory)
    result = build_changes.preview(directory, plan, build_changes.saved_rows(plan),
                                   _choir_change_set())
    assert not result.refused and result.stale_reason == ""
    build_changes.keep(directory, result)
    record = _plan(directory)["meta"]["input_list"]
    assert record["sha256"] == conventions_ref.file_sha256(directory / "input.csv")
    assert record["text"] == (directory / "input.csv").read_text()


def test_keep_leaves_it_stale_and_says_why_when_the_list_changed_otherwise_too(tmp_path):
    from atoo import conventions_ref

    directory = _built_and_edited(tmp_path, notes_too=True)
    plan = _plan(directory)
    result = build_changes.preview(directory, plan, build_changes.saved_rows(plan),
                                   _choir_change_set())
    assert not result.refused
    assert result.stale_reason == (
        "input.csv has other changes since the plan last took it in (MIC4), so the plan "
        "still reads Stale: Save or Build Changes those rows, or Rebuild Plan")
    assert "NOTE after Keep: input.csv has other changes" in build_changes.summary(result)
    build_changes.keep(directory, result)
    record = _plan(directory)["meta"]["input_list"]
    assert record["sha256"] != conventions_ref.file_sha256(directory / "input.csv")
