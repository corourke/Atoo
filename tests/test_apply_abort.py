"""An apply that loses the desk partway, or is stopped, files what landed.

The audit's sequence: a confirmed apply loses the desk partway and walked on
at about 6 s a setting with no abort and no Stop; the operator pressed
Ctrl-C, the only thing available; no journal existed, because it was written
once, after the whole run; and Undo had nothing to work from. Each piece is
pinned here against the real write loop:

* a desk that goes quiet stops the run (the client judges it gone,
  `console.WingConsole._desk_gone`, and the run stops on that), and a live
  desk that never answers a few addresses does not;
* Ctrl-C, the UI's Stop and an error each end the run with its journal on
  disk, marked `aborted` by `_write_journal` itself, and the journal is
  saved as the run goes;
* Undo reverses exactly what landed;
* the CLI exits 130 on a stop and says how to undo; the UI's write thread is
  not a daemon, its Stop works, and shutdown waits for the journal.

The desk is the Demo's simulated rig (`atoo.demo_desk.demo_rig_values`) on a
real UDP socket (`tests/udp_desk.UdpDesk`) where the run needs the real
client's timeouts, and `FakeConsole` where it needs to stop at an exact write.
"""

from __future__ import annotations

import copy
import json
import threading
import time
from pathlib import Path

import pytest

from atoo import apply as apply_module
from atoo import journal_stack
from atoo.apply import (INTERRUPTED_REASON, STOPPED_REASON, UNFINISHED_REASON,
                        _build_write_targets, _values_equal, apply_plan)
from atoo.console import OscReply, WingConsole
from atoo.demo_desk import demo_rig_values
from atoo.progress import StopSignal, stop_scope
from atoo.undo import ALREADY_RESTORED, REVERSED, undo_from_journal
from tests.snap_desk import SnapDesk
from tests.test_undo import DeskConsole
from tests.udp_desk import UdpDesk

FIXTURES = Path(__file__).parent / "fixtures"
#: The Demo show's plan, frozen (`tests/fixtures/README.md`), on the Demo's rig.
DEMO_PLAN = json.loads((FIXTURES / "demo-preview" / "plan.json").read_text())


def _quiet_rig(after_writes):
    return UdpDesk(SnapDesk(demo_rig_values()), quiet_after_writes=after_writes)


# ---------------------------------------------------------------------------
# The desk goes quiet partway
# ---------------------------------------------------------------------------

def test_an_apply_that_loses_the_desk_partway_stops_and_journals_what_landed(tmp_path):
    """The verifier's run: the desk went quiet after 100 writes and the apply
    walked on for 61 s at a 0.05 s timeout (12 minutes at the default),
    `aborted=False`. Now it stops after three unanswered requests and a check,
    says why, and the journal on disk holds every write that was sent."""
    path = tmp_path / "journal.json"
    with _quiet_rig(after_writes=60) as desk:
        console = WingConsole("127.0.0.1", port=desk.port, timeout=0.05)
        started = time.monotonic()
        result = apply_plan(DEMO_PLAN, console, dry_run=False, journal_path=str(path),
                            full_apply=True)
        elapsed = time.monotonic() - started
        console.close()

    assert result.aborted and not result.stopped
    assert result.abort_reason == ("the desk stopped answering: no answer to the last 3 "
                                   "requests, nor to /? after them")
    assert elapsed < 30, f"took {elapsed:.1f}s to notice the desk had gone"
    # Every write the desk took is a landed record; one sent after it went
    # quiet is `unreadable` with no ack; nothing after the judgement is sent.
    landed = result.landed
    silent = [w for w in landed if w.status == "unreadable" and w.ack is None]
    assert len(landed) - len(silent) == desk.writes == 60
    assert 1 <= len(silent) <= 2
    summary = result.summary().splitlines()
    assert summary[0].startswith("ABORTED: lost the connection to the console (the desk "
                                 "stopped answering")
    assert f"{len(landed)} write(s) were sent before it stopped, the last to " \
           f"{landed[-1].address}" in summary[1]

    journal = json.loads(path.read_text())
    assert journal["aborted"] is True and journal["abort_reason"] == result.abort_reason
    assert [w["address"] for w in journal["writes"]] == [w.address for w in result.writes]


def test_undo_of_a_partial_journal_reverses_exactly_what_landed(tmp_path):
    """The point of the journal: once the desk is back, Undo puts back every
    write that landed, and leaves alone the ones the desk never took."""
    path = tmp_path / "journal.json"
    before = demo_rig_values()
    with _quiet_rig(after_writes=40) as desk:
        console = WingConsole("127.0.0.1", port=desk.port, timeout=0.05)
        result = apply_plan(DEMO_PLAN, console, dry_run=False, journal_path=str(path),
                            full_apply=True)
        assert result.aborted
        console.close()
        desk.quiet_after_writes = None          # the desk comes back
        console = WingConsole("127.0.0.1", port=desk.port, timeout=0.05)   # `atoo undo`'s own
        undone = undo_from_journal(json.loads(path.read_text()), console, dry_run=False)
        console.close()

    assert not undone.aborted and not undone.refused and not undone.failed
    verdicts = {s.address: s.verdict for s in undone.steps}
    for record in result.landed:
        if record.status == "unreadable" and record.ack is None:   # never taken
            assert verdicts[record.address] == ALREADY_RESTORED
        else:
            assert verdicts[record.address] in (REVERSED, ALREADY_RESTORED)
        held = desk.desk.values.get(record.address)
        assert _values_equal(record.value_type, held, before.get(record.address),
                             record.address), record.address


def test_a_live_desk_that_never_answers_some_addresses_is_not_a_dead_desk():
    """A WING leaves some leaves unanswered (a graphic EQ's bands). Several in
    a row are not a verdict: the desk is asked for the last address it did
    answer, it answers, and the run goes on."""
    targets, _ = _build_write_targets(DEMO_PLAN, True)
    rig = demo_rig_values()
    run = [t.address for t in targets if t.address in rig][30:36]
    with UdpDesk(SnapDesk(rig), silent=set(run)) as desk:
        console = WingConsole("127.0.0.1", port=desk.port, timeout=0.05, window=1)
        result = apply_plan(DEMO_PLAN, console, dry_run=False, full_apply=True)
        console.close()
    assert not result.aborted, result.abort_reason
    by_address = {w.address: w for w in result.writes}
    assert all(by_address[a].status == "unreadable_skipped" for a in run)


# ---------------------------------------------------------------------------
# Stopped by the operator, or by an error
# ---------------------------------------------------------------------------

def _rig_console():
    targets, _ = _build_write_targets(DEMO_PLAN, True)
    state = {t.address: ("", "s") if t.value_type == "s" else (0, t.value_type)
             for t in targets}
    return DeskConsole(state)


class _HookedConsole(DeskConsole):
    """Calls `hook(n)` as it is sent its n-th write, before taking it."""

    def __init__(self, state, hook):
        super().__init__(state)
        self.hook = hook
        self.sent = 0

    def set_node(self, address, command):
        self.sent += 1
        self.hook(self.sent)
        return super().set_node(address, command)

    def set_param(self, address, value, value_type="f"):
        self.sent += 1
        self.hook(self.sent)
        return super().set_param(address, value, value_type)


def _hooked(hook):
    return _HookedConsole(_rig_console().state, hook)


def test_ctrl_c_partway_files_the_journal_and_undo_reverses_it(tmp_path):
    """Ctrl-C lands while a write is on the wire. The run returns stopped,
    its journal on disk: what landed, and the write in flight as `unreadable`
    (sent, fate unknown) -- which Undo reads before touching."""
    def hook(n):
        if n == 25:
            raise KeyboardInterrupt

    console = _hooked(hook)
    before = copy.deepcopy(console.state)
    path = tmp_path / "journal.json"
    result = apply_plan(DEMO_PLAN, console, dry_run=False, journal_path=str(path))

    assert result.aborted and result.stopped and result.abort_reason == INTERRUPTED_REASON
    assert len(result.landed) == 25
    assert result.landed[-1].status == "unreadable" and result.landed[-1].ack is None
    assert result.summary().startswith("STOPPED: interrupted (Ctrl-C).")
    journal = json.loads(path.read_text())
    assert journal["aborted"] is True and journal["stopped"] is True
    assert len(journal["writes"]) == len(result.writes)

    console.hook = lambda n: None
    undone = undo_from_journal(journal, console, dry_run=False)
    assert not undone.aborted and not undone.refused
    assert {s.address: s.verdict for s in undone.steps}[result.landed[-1].address] \
        == ALREADY_RESTORED
    for record in result.landed:
        assert console.state[record.address][0] == before[record.address][0]


def test_the_stop_button_stops_the_write_loop_before_its_next_setting(tmp_path):
    """The UI's Stop is a `progress.StopSignal`. The write loop looks at it
    before each setting: the write in hand finishes and is read back, and
    nothing after it is sent."""
    signal = StopSignal()

    def hook(n):
        if n == 10:
            signal.stop()

    console = _hooked(hook)
    path = tmp_path / "journal.json"
    with stop_scope(signal):
        result = apply_plan(DEMO_PLAN, console, dry_run=False, journal_path=str(path))
    assert result.stopped and result.abort_reason == STOPPED_REASON
    assert console.sent == 10 and len(result.landed) == 10
    assert all(w.status == "match" for w in result.landed)
    journal = json.loads(path.read_text())
    assert journal["aborted"] and journal["stopped"] and journal["abort_reason"] == STOPPED_REASON


def test_a_stop_during_the_read_before_the_writes_ends_the_run_there(tmp_path):
    """The read before a full apply's writes is half a minute on a Compact. A
    Stop pressed in it ends the run there, with nothing written, rather than
    when the writes begin."""
    signal = StopSignal()
    with UdpDesk(SnapDesk(demo_rig_values())) as desk:
        console = WingConsole("127.0.0.1", port=desk.port, timeout=0.05)
        original_get_many = console.get_many

        def get_many(addresses, **kwargs):
            signal.stop()       # pressed while the up-front read is going
            return original_get_many(addresses, **kwargs)

        console.get_many = get_many
        path = tmp_path / "journal.json"
        with stop_scope(signal):
            result = apply_plan(DEMO_PLAN, console, dry_run=False, journal_path=str(path),
                                full_apply=True)
        console.close()
    assert result.stopped and result.abort_reason == STOPPED_REASON
    assert result.landed == [] and desk.writes == 0
    # Stopped in the read: a fraction of its ~2,900 requests went out.
    assert len(desk.requests) < 500, len(desk.requests)
    assert json.loads(path.read_text())["stopped"] is True


def test_a_preview_is_not_stopped_by_a_stop_signal():
    """Stop is for writes; a preview inside a stopped scope reads on (a
    build's own previews answer to the build's stop, not this one)."""
    signal = StopSignal()
    signal.stop()
    with stop_scope(signal):
        result = apply_plan(DEMO_PLAN, _rig_console(), dry_run=True)
    assert not result.aborted


def test_an_error_partway_files_the_journal_and_is_raised(tmp_path):
    def hook(n):
        if n == 7:
            raise RuntimeError("the client broke")

    path = tmp_path / "journal.json"
    with pytest.raises(RuntimeError):
        apply_plan(DEMO_PLAN, _hooked(hook), dry_run=False, journal_path=str(path))
    journal = json.loads(path.read_text())
    assert journal["aborted"] is True
    assert journal["abort_reason"] == "stopped by an error: RuntimeError: the client broke"
    assert sum(1 for w in journal["writes"] if w["method"]) == 7


def test_the_journal_is_on_disk_while_the_run_writes(tmp_path, monkeypatch):
    """Saved as the run goes, marked unfinished: a run killed outright (no
    `finally` runs) still leaves the writes it had recorded. The last save
    replaces it with the finished journal."""
    monkeypatch.setattr(apply_module, "JOURNAL_SAVE_SECONDS", 0.0)
    path = tmp_path / "journal.json"
    seen = {}

    def hook(n):
        if n == 30:
            seen.update(json.loads(path.read_text()))
            monkeypatch.setattr(apply_module, "JOURNAL_SAVE_SECONDS", 1.0)

    apply_plan(DEMO_PLAN, _hooked(hook), dry_run=False, journal_path=str(path))
    assert seen["aborted"] is True and seen["abort_reason"] == UNFINISHED_REASON
    assert sum(1 for w in seen["writes"] if w["method"]) == 29
    final = json.loads(path.read_text())
    assert final["aborted"] is False and final["abort_reason"] is None
    assert not list(tmp_path.glob("*.saving"))


def test_a_run_killed_outright_leaves_its_last_save_where_undo_finds_it(tmp_path, monkeypatch):
    """A process killed with no `finally` (power, SIGKILL) leaves the journal
    as last saved: on the bundle's stack (its self-heal reads `journals/`),
    marked as a run that did not finish, and undoable."""
    monkeypatch.setattr(apply_module, "JOURNAL_SAVE_SECONDS", 0.0)
    path = journal_stack.new_entry_path(tmp_path, "apply")
    killed = {}

    def hook(n):
        if n == 20:
            killed["text"] = path.read_text()
            raise KeyboardInterrupt      # (its own last save is then replaced)

    console = _hooked(hook)
    before = copy.deepcopy(console.state)
    apply_plan(DEMO_PLAN, console, dry_run=False, journal_path=str(path))
    path.write_text(killed["text"])           # what the kill would have left

    top = journal_stack.top(tmp_path)
    assert top is not None and top.path == path and top.aborted
    assert top.summary.startswith("ABORTED: the run did not finish")
    console.hook = lambda n: None
    undone = undo_from_journal(json.loads(path.read_text()), console, dry_run=False)
    assert len(undone.reversed_steps) == 19 and not undone.refused
    for step in undone.steps:
        assert console.state[step.address][0] == before[step.address][0]


# ---------------------------------------------------------------------------
# An undo that is stopped (the undo stack's `aborted` flag, now real)
# ---------------------------------------------------------------------------

def test_a_stopped_undo_is_journalled_as_aborted_and_does_not_pop_its_target(tmp_path):
    """`journal_stack._live` keeps a partial undo's target on the stack. It
    reads `aborted` from the undo's journal, which `_write_journal` now
    writes (it never did: the audit's P2-H4)."""
    rows = [{"address": f"/ch/{n}/name", "description": f"ch {n}", "value_type": "s",
             "method": "node", "ack": "OK", "prior_value": "", "intended_value": f"In {n}",
             "readback_value": f"In {n}", "status": "match", "timestamp": "t"}
            for n in (1, 2, 3)]
    applied = {"generated_at": "t", "dry_run": False, "writes": rows, "warnings": [],
               "replies_discarded": 0, "replies_used": 0}
    apply_path = tmp_path / "apply.json"
    apply_path.write_text(json.dumps(applied))
    entry = journal_stack.record(tmp_path, "apply", apply_path)

    def hook(n):
        if n == 2:
            raise KeyboardInterrupt

    console = _HookedConsole({f"/ch/{n}/name": (f"In {n}", "s") for n in (1, 2, 3)}, hook)
    undo_path = journal_stack.new_entry_path(tmp_path, "undo")
    result = undo_from_journal(applied, console, dry_run=False, journal_path=str(undo_path))
    assert result.aborted and result.stopped and result.abort_reason == INTERRUPTED_REASON
    assert result.summary().startswith("STOPPED: interrupted (Ctrl-C).")

    written = json.loads(undo_path.read_text())
    assert written["aborted"] is True and written["stopped"] is True
    partial = journal_stack.record(tmp_path, "undo", undo_path, undo_of=entry.id)
    assert partial.aborted
    assert journal_stack.top(tmp_path).id == entry.id, "a partial undo must not pop"


def test_an_undo_that_loses_the_desk_partway_stops(tmp_path):
    rows = [{"address": f"/ch/{n}/name", "description": f"ch {n}", "value_type": "s",
             "method": "node", "ack": "OK", "prior_value": "", "intended_value": f"In {n}",
             "readback_value": f"In {n}", "status": "match", "timestamp": "t"}
            for n in range(1, 9)]
    applied = {"generated_at": "t", "dry_run": False, "writes": rows, "warnings": []}
    values = {f"/ch/{n}/name": f"In {n}" for n in range(1, 9)}
    with UdpDesk(SnapDesk(values), quiet_after_writes=2) as desk:
        console = WingConsole("127.0.0.1", port=desk.port, timeout=0.05)
        path = tmp_path / "undo.json"
        result = undo_from_journal(applied, console, dry_run=False, journal_path=str(path))
        console.close()
    assert result.aborted and not result.stopped
    assert result.abort_reason.startswith("the desk stopped answering")
    assert json.loads(path.read_text())["aborted"] is True


# ---------------------------------------------------------------------------
# The command line
# ---------------------------------------------------------------------------

def test_ctrl_c_in_atoo_apply_exits_130_with_the_journal_on_the_stack(
        tmp_path, monkeypatch, capsys):
    """`apply_cmd` files the partial journal on the bundle's stack, says what
    landed and the command that takes it back, and exits 130 as a stopped
    build does."""
    from atoo import cli

    show = tmp_path / "show"
    show.mkdir()
    (show / "plan.json").write_text(json.dumps(DEMO_PLAN))

    def hook(n):
        if n == 12:
            raise KeyboardInterrupt

    class _Desk(_HookedConsole):
        def __init__(self, *a, **k):
            super().__init__(_rig_console().state, hook)

        def identity(self):
            return OscReply(address="/?", typetag="s",
                            args=["WING,198.51.100.1,DESK,wing-compact,SER,1"])

        def close(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr("atoo.console.WingConsole", _Desk)
    code = cli.main(["apply", "--show", str(show), "--console", "198.51.100.1",
                     "--confirm", "--skip-verify", "--no-init"])
    out, err = capsys.readouterr()
    assert code == 130, out + err
    assert "STOPPED: interrupted (Ctrl-C)." in out
    assert "The desk holds 12 write(s) of this run" in err
    assert f"atoo undo --show {show}" in err
    [entry] = journal_stack.entries(show)
    assert entry.aborted and entry.kind == "apply"
    assert sum(1 for w in json.loads(entry.path.read_text())["writes"] if w["method"]) == 12


def test_ctrl_c_outside_a_write_stops_quietly(monkeypatch, capsys):
    from atoo import cli

    def interrupted(argv):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_main", interrupted)
    assert cli.main(["apply"]) == 130
    assert "Interrupted." in capsys.readouterr().err


# ---------------------------------------------------------------------------
# The web UI
# ---------------------------------------------------------------------------

def test_the_ui_runs_a_write_on_a_thread_that_is_not_a_daemon_and_waits_for_it(monkeypatch):
    """A daemon thread is killed where it stands at interpreter exit, with no
    `finally`: the verifier's `atoo ui` exited 0 with 46 writes on the desk
    and `journals/` empty. The write's thread is not a daemon, and
    `finish_before_exit` stops it and waits."""
    from atoo import cli
    from atoo.webui import ApplyRun, BuildRun

    done = threading.Event()

    def fake_main(argv):
        while not apply_module._stop_requested():
            time.sleep(0.01)
        done.set()
        return 130

    monkeypatch.setattr(cli, "main", fake_main)
    run = ApplyRun()
    assert run.start(["apply"], lambda code: [])
    assert run._thread.daemon is False
    assert run.finish_before_exit(timeout=5) and done.is_set()
    assert BuildRun.writes_desk is False


@pytest.fixture
def stoppable(monkeypatch):
    from tests.test_webui_apply import _Desk, _seeded_state

    reached, release = threading.Event(), threading.Event()

    class _PausingDesk(_Desk):
        sent = 0

        def _sending(self):
            type(self).sent += 1
            if type(self).sent == 15:
                reached.set()
                release.wait(10)

        def set_node(self, address, command):
            self._sending()
            return super().set_node(address, command)

        def set_param(self, address, value, value_type="f"):
            self._sending()
            return super().set_param(address, value, value_type)

    _PausingDesk.sent = 0
    _PausingDesk.made = []
    monkeypatch.setattr("atoo.console.WingConsole", _PausingDesk)
    return _PausingDesk, _seeded_state, reached, release


def test_the_apply_pages_stop_ends_a_write_with_its_journal_filed(tmp_path, stoppable):
    from tests.test_webui_apply import CLEAN_PLAN, _app, _bundle, _wait, fastapi_testclient
    from tests.webui_page import armed

    desk, seeded_state, reached, release = stoppable
    desk.next_state = seeded_state(CLEAN_PLAN)
    directory = _bundle(tmp_path, CLEAN_PLAN)
    with fastapi_testclient.TestClient(_app(directory)) as c:
        assert c.post("/api/apply/stop").status_code == 409     # nothing running
        r = c.post("/api/apply/run", json=armed(c, "/api/apply/run"))
        assert r.status_code == 200, r.text
        assert reached.wait(30)
        stopped = c.post("/api/apply/stop")
        assert stopped.status_code == 200 and stopped.json()["stop_requested"] is True
        release.set()
        status = _wait(c)

    assert status["exit_code"] == 130
    result = status["result"]
    assert result["aborted"] and result["stopped"] and result["landed"] == 15
    assert result["summary"].startswith("STOPPED: you pressed Stop.")
    [finding] = [f for f in status["findings"] if f["code"] == "apply.aborted"]
    assert finding["severity"] == "error"
    assert finding["message"].startswith("You stopped it part way through this apply: 15 "
                                         "write(s) reached the desk")
    assert "Undo takes them back" in finding["fix"]
    [entry] = journal_stack.entries(directory)
    assert entry.aborted and json.loads(entry.path.read_text())["stopped"] is True
    # History's row says who stopped it, not that the connection was lost.
    assert entry.summary.startswith("STOPPED: you pressed Stop.")


def test_the_apply_page_has_a_stop_button_for_a_write():
    """The page's Stop (`apply.js`), served: a button beside each write
    button, posting to `/api/apply/stop`."""
    static = Path(apply_module.__file__).parent / "web" / "static"
    html = (static / "shell.html").read_text()
    js = (static / "apply.js").read_text()
    assert 'id="apply-stop-btn"' in html and 'id="undo-stop-btn"' in html
    assert '"/api/apply/stop"' in js and "result.stopped" in js
