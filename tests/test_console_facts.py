"""Socket group counts (`GROUP=COUNT,...`), as the browser's field and the command line state them."""

from __future__ import annotations

import pytest

from atoo import cli, console_facts


@pytest.mark.parametrize("spec, expected", [
    (None, {}), ("", {}), (" , ", {}),
    ("LCL=8", {"LCL": 8}), (" LCL = 8 , A=48 ", {"LCL": 8, "A": 48}),
])
def test_socket_counts_are_group_equals_count(spec, expected):
    assert console_facts.parse_socket_counts(spec) == expected


@pytest.mark.parametrize("spec", ["BUS 5-6", "LCL", "LCL=", "=8", "LCL=lots", "LCL=-1", "LCL=8.5",
                                  "A=\u00b2"])
def test_a_socket_count_that_is_not_group_equals_count_says_what_to_write(spec):
    with pytest.raises(ValueError, match="GROUP=COUNT") as caught:
        console_facts.parse_socket_counts(spec)
    assert repr(spec.strip()) in str(caught.value) or spec.split(",")[0].strip() in str(caught.value)


def test_the_command_line_stops_with_the_reason_and_exit_2_before_touching_the_desk(
        tmp_path, capsys):
    plan = tmp_path / "plan.json"
    plan.write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit) as stop:
        cli.main(["apply", "--plan", str(plan), "--console", "192.0.2.1",
                  "--clean-output-sockets", "BUS 5-6"])
    assert stop.value.code == 2
    err = capsys.readouterr().err
    assert "'BUS 5-6' is not a socket group and its count" in err and "Traceback" not in err


# --- the desk's object counts and ranges are stated once ------

def test_the_object_counts_and_ranges_are_not_restated_elsewhere():
    """`CAPACITY`, `NAME_MAX_CHARS`, `FX_SLOTS`, `MINUS_INF_DB` and
    `FADER_DB_RANGE` are the authority. A module that writes one of them as a
    literal beside the name of what it counts is the next place a model- or
    firmware-specific change lands in one place and not the others."""
    import re
    from pathlib import Path

    from atoo import console_facts

    package = Path(console_facts.__file__).parent
    caps = console_facts.CAPACITY
    restated = [
        re.compile(rf"\bchannels(?::\s*int)?\s*=\s*{caps['ch']}\b"),
        re.compile(rf"\baux(?::\s*int)?\s*=\s*{caps['aux']}\b"),
        re.compile(rf"\bbuses(?::\s*int)?\s*=\s*{caps['bus']}\b"),
        re.compile(rf"\bmains(?::\s*int)?\s*=\s*{caps['main']}\b"),
        re.compile(rf"\bmatrices(?::\s*int)?\s*=\s*{caps['mtx']}\b"),
        re.compile(rf"\bdcas(?::\s*int)?\s*=\s*{caps['dca']}\b"),
        re.compile(rf"\bmute_groups(?::\s*int)?\s*=\s*{caps['mgrp']}\b"),
        re.compile(rf'"(?:channel|ch)":\s*{caps["ch"]}\b'),
        re.compile(rf'"(?:busses|bus)":\s*{caps["bus"]}\b'),
        re.compile(rf'"mute_groups":\s*{caps["mgrp"]}\b'),
        re.compile(rf"len\(name\)\s*>\s*{console_facts.NAME_MAX_CHARS}\b"),
        re.compile(rf"engine\s*<=\s*{console_facts.FX_SLOTS}\b"),
        re.compile(r"=\s*-144\.0\b"),
        re.compile(r'"maximum":\s*10\.0\b'),
    ]
    found = []
    for path in sorted(package.glob("*.py")):
        if path.name == "console_facts.py":
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            found += [f"{path.name}:{number}: {line.strip()}"
                      for pattern in restated if pattern.search(line)]
    assert found == [], "\n".join(found)


def test_the_read_counts_are_the_capacity():
    from atoo import console_facts

    caps = console_facts.CAPACITY
    assert console_facts.READ_COUNTS == {
        "channels": caps["ch"], "aux": caps["aux"], "buses": caps["bus"], "mains": caps["main"],
        "matrices": caps["mtx"], "dcas": caps["dca"], "mute_groups": caps["mgrp"]}
