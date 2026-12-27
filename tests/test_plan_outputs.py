"""Where an output is patched, read in one place (`atoo/plan_outputs.py`).

An earlier change named an output's connection to its sockets `patch`/`patches`
(it was `socket`/`sockets`), and for a time every reader also read the old
keys. An earlier change rewrote the plans that still used them and deleted that
reading: the old keys are now a schema error like any other unknown field,
and the guard below fails on a file this repository ships that still has
them. The plans here are built from `tests/fixtures/`, never from a bundle
under `examples/`.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from atoo import plan_outputs
from atoo.plan_schema import GENERATION_SCHEMA, OUTPUT_SCHEMA
from atoo.verify_plan import verify_plan

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize("entry,expected", [
    ({"patches": [{"group": "A", "sockets": [1]}], "patch": {"group": "B", "sockets": [2]}},
     [{"group": "A", "sockets": [1]}]),
    ({"patches": [], "patch": {"group": "B", "sockets": [2]}}, [{"group": "B", "sockets": [2]}]),
    ({"patch": None}, []),
    ({"patch": [1, 2]}, []),             # a list is not a patch: the schema check names it
    ({}, []),
    (None, []),
])
def test_output_patches_reads_the_fan_out_first(entry, expected):
    assert plan_outputs.output_patches(entry) == expected


def test_output_patch_is_the_one_patch():
    assert plan_outputs.output_patch({"patch": {"group": "LCL", "sockets": [2]}}) == \
        {"group": "LCL", "sockets": [2]}
    assert plan_outputs.output_patch({"patches": [{"group": "LCL", "sockets": [2]}]}) is None
    assert plan_outputs.output_patch("LCL 2") is None


def test_the_schema_asks_for_patch_and_does_not_know_socket():
    for schema in (OUTPUT_SCHEMA, GENERATION_SCHEMA["properties"]["outputs"]["additionalProperties"]):
        assert {"patch", "patches"} <= set(schema["properties"])
        assert not {"socket", "sockets"} & set(schema["properties"])


def test_a_plan_from_before_the_rename_is_told_plainly_at_error():
    """Nothing reads `socket`/`sockets` any more, so a plan that still says
    them (built before 2026-09-28) cannot be patched as it stands: verify,
    and so apply and the page, say so at ERROR, name the key and the way
    out, and say it once rather than as a schema line too."""
    plan = json.loads((FIXTURES / "touringband.plan.json").read_text())
    plan["outputs"]["Matrix"]["socket"] = plan["outputs"]["Matrix"].pop("patch")
    plan["busses"]["Drums"]["destination"]["socket"] = {"group": "LCL", "sockets": [1]}
    result = verify_plan(plan)
    stale = [f for f in result.errors if f.code == "plan.old-patch-key"]
    assert [(f.where, f.fix) for f in stale] == [
        ("outputs[Matrix]", "rebuild the plan, or rename `socket` to `patch` in plan.json"),
        ("busses[Drums].destination", "rebuild the plan, or rename `socket` to `patch` in plan.json")]
    assert stale[0].message == ("`socket` is what plans called `patch` before 2026-09-28, and "
                                "nothing reads it now, so the patch it holds cannot be read: "
                                "rebuild the plan, or rename `socket` to `patch` in plan.json")
    assert not [f for f in result.findings if f.code == "schema"]
    # Nothing reads the old key: renamed, the plan verifies clean of it.
    plan["outputs"]["Matrix"]["patch"] = plan["outputs"]["Matrix"].pop("socket")
    del plan["busses"]["Drums"]["destination"]["socket"]
    assert not [f for f in verify_plan(plan).findings if f.code in ("plan.old-patch-key", "schema")]


def test_an_output_with_no_patch_is_output_no_patch():
    plan = json.loads((FIXTURES / "touringband.plan.json").read_text())
    plan["outputs"]["Matrix"]["patch"] = None
    plan["outputs"]["Matrix"].pop("patches", None)
    result = verify_plan(plan)
    assert "output.no-patch" in {f.code for f in result.warnings}


def _old_keys(document, path="") -> list[str]:
    """Where a plan anywhere in `document` still says `socket`/`sockets` on
    an output or a bus's destination."""
    found = []
    if isinstance(document, dict):
        looks_like_plan = isinstance(document.get("outputs"), (dict, list)) \
            or isinstance(document.get("busses"), (dict, list))
        if looks_like_plan:
            outputs = document.get("outputs")
            entries = list(outputs.items()) if isinstance(outputs, dict) else \
                list(enumerate(outputs or []))
            for name, entry in entries:
                if isinstance(entry, dict) and {"socket", "sockets"} & set(entry):
                    found.append(f"{path}/outputs/{name}")
            busses = document.get("busses")
            items = list(busses.items()) if isinstance(busses, dict) else \
                list(enumerate(busses or []))
            for name, bus in items:
                if not isinstance(bus, dict):
                    continue
                for dest in [bus.get("destination"), *(bus.get("destinations") or [])]:
                    if isinstance(dest, dict) and {"socket", "sockets"} & set(dest):
                        found.append(f"{path}/busses/{name}/destination")
        for key, value in document.items():
            found += _old_keys(value, f"{path}/{key}")
    elif isinstance(document, list):
        for i, value in enumerate(document):
            found += _old_keys(value, f"{path}[{i}]")
    return found


def test_no_plan_this_repository_ships_says_socket():
    """The fixtures, the user guide's demo plans, the starter set and the
    package: each was rewritten when the reading of the old keys went."""
    stale = []
    for top in ("tests/fixtures", "docs/user/demo", "starter", "atoo"):
        for path in sorted((ROOT / top).rglob("*.json")):
            try:
                document = json.loads(path.read_text(encoding="utf-8"))
            except (ValueError, UnicodeDecodeError):
                continue
            stale += [f"{path.relative_to(ROOT)}: {where}" for where in _old_keys(document)]
    assert stale == [], "\n".join(stale)


def test_the_guard_finds_an_old_key():
    assert _old_keys({"outputs": {"Main": {"socket": {"group": "LCL", "sockets": [1]}}}}) == \
        ["/outputs/Main"]
    assert _old_keys({"plan": {"busses": {"B": {"destination": {"sockets": []}}}}}) == \
        ["/plan/busses/B/destination"]
