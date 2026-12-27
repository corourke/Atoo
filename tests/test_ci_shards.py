"""CI runs the suite as shards (`pytest --shard I/N`, `tests/conftest.py`):
every test file is in exactly one shard, a file never splits, and the shards
come out about even."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from conftest import shard_files

ROOT = Path(__file__).resolve().parents[1]


def test_each_file_is_in_exactly_one_shard_and_the_shards_are_even():
    counts = {f"tests/test_{n}.py": (n * 7) % 40 + 1 for n in range(60)}
    shards = shard_files(counts, 3)
    assert set().union(*shards) == set(counts)
    assert sum(len(s) for s in shards) == len(counts)
    loads = [sum(counts[f] for f in s) for s in shards]
    assert max(loads) - min(loads) <= max(counts.values())
    assert shard_files(counts, 3) == shards                  # every job agrees


def _collected(shard: "str | None") -> set:
    env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(ROOT)}
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider",
         *(["--shard", shard] if shard else []),
         "tests/test_ci_shards.py", "tests/test_bundle.py", "tests/test_sheet_csv.py"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
    assert done.returncode in (0, 5), done.stdout + done.stderr
    return {line for line in done.stdout.splitlines() if "::" in line}


def test_the_shards_of_a_run_are_the_whole_run():
    whole = _collected(None)
    parts = [_collected(f"{i}/3") for i in (1, 2, 3)]
    assert set().union(*parts) == whole
    assert sum(len(p) for p in parts) == len(whole)


def test_a_shard_given_wrongly_is_refused():
    env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(ROOT)}
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider",
         "--shard", "4/3", "tests/test_ci_shards.py"], cwd=ROOT, env=env, capture_output=True,
        text=True, timeout=300)
    assert done.returncode != 0 and "give it as I/N" in done.stdout + done.stderr


def test_a_run_of_another_tree_inside_a_shard_collects_all_of_it(tmp_path):
    """A test that runs pytest on another tree (`test_publish.py` does) gets
    that tree's every test, whatever shard this run is: the shard is an
    option, which a child process does not inherit. As the environment
    variable `ATOO_TEST_SHARD` it was inherited, and deselected the other
    tree's one test whenever the parent was in a shard past 1."""
    tests = tmp_path / "tests"
    (tests / "fixtures").mkdir(parents=True)
    (tests / "fixtures" / "real_plans.json").write_text("{}", encoding="utf-8")
    (tests / "conftest.py").write_text((ROOT / "tests" / "conftest.py").read_text(
        encoding="utf-8"), encoding="utf-8")
    (tests / "test_one.py").write_text("def test_one():\n    pass\n", encoding="utf-8")
    env = {**os.environ, "ATOO_TEST_SHARD": "2/3"}   # the old leak, set on purpose
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--rootdir",
         str(tmp_path), str(tests)], cwd=tmp_path, env=env, capture_output=True, text=True,
        timeout=300)
    assert done.returncode == 0 and "1 passed" in done.stdout, done.stdout + done.stderr

