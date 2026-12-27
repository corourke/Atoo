"""A desk that stops answering is not a clean desk.

The audit's sequence: a Watch running against a desk that rebooted, or a
laptop that dropped off the network, read nothing -- 0 of about 6,300 values --
found nothing, reported every earlier finding as cleared, and the page read
ALL OK. On a desk that went quiet each pass took about 40 minutes at the
default timeout. And the page started a Watch on a desk the network refused,
which the command line already refused.

Pinned here:

* the client (`console.WingConsole`) judges a desk gone after three
  unanswered requests and an unanswered `/?`, answers every request after
  that at once with a socket-error reply, and finds the desk again when it
  answers; a live desk that leaves a few leaves unanswered is not gone;
* a reading that never reached the desk says so (`ConsoleState.unreachable`);
* Watch reports it as W006, an ERROR, clears nothing while it lasts, and
  compares the next good pass with the last one that reached the desk.

The desk is the Demo's simulated WING (`atoo.demo_desk.DemoDesk`) or the
test desk on a real UDP socket (`tests/udp_desk.UdpDesk`).
"""

from __future__ import annotations

import time

import pytest

from atoo import console as console_module
from atoo.audit import read_console_state
from atoo.console import WingConsole
from atoo.demo_desk import DemoDesk, demo_rig_values
from atoo.watch import DESK_UNREACHABLE_RULE_ID, watch
from atoo.webui import _WatchPresenter, console_provider_factory
from tests.snap_desk import SnapDesk
from tests.udp_desk import UdpDesk


@pytest.fixture
def quick_recheck(monkeypatch):
    monkeypatch.setattr(console_module, "GONE_RECHECK_SECONDS", 0.2)


def _quiet_after(desk: DemoDesk):
    """Make `desk` go quiet (and come back) on demand."""
    state = {"quiet": False}
    answer = desk._answer
    desk._answer = lambda address, typetag, args: (
        None if state["quiet"] else answer(address, typetag, args))
    return state


# ---------------------------------------------------------------------------
# The client
# ---------------------------------------------------------------------------

def test_the_client_judges_a_quiet_desk_gone_and_answers_at_once_after(quick_recheck):
    with UdpDesk(SnapDesk(demo_rig_values()), quiet_after_writes=0) as desk:
        console = WingConsole("127.0.0.1", port=desk.port, timeout=0.05, window=1)
        replies = [console.get("/ch/1/name") for _ in range(3)]
        assert replies == [None, None, None] and console.gone is None
        started = time.monotonic()
        judged = console.get("/ch/1/name")          # asks /? first; no answer
        assert judged.is_socket_error and judged.args[0] == console.gone
        assert console.gone == ("the desk stopped answering: no answer to the last 3 "
                                "requests, nor to /? after them")
        asked = len(desk.requests)
        after = [console.get(f"/ch/{n}/name") for n in range(2, 40)]
        assert all(r.is_socket_error for r in after)
        assert len(desk.requests) == asked, "a request after the judgement is never sent"
        assert time.monotonic() - started < 1.0
        console.close()


def test_the_client_finds_the_desk_again_when_it_answers(quick_recheck):
    with UdpDesk(SnapDesk(demo_rig_values()), quiet_after_writes=0) as desk:
        console = WingConsole("127.0.0.1", port=desk.port, timeout=0.05, window=1)
        for _ in range(4):
            console.get("/ch/1/name")
        assert console.gone is not None
        desk.quiet_after_writes = None              # the desk is back
        time.sleep(0.25)
        reply = console.get("/ch/1/name")
        assert reply is not None and not reply.is_transport_error
        assert console.gone is None and console.unanswered_run == 0
        console.close()


def test_a_live_desk_that_leaves_some_leaves_unanswered_is_not_gone():
    """A WING does not answer a leaf it does not have (a graphic EQ's band, a
    family it lacks). Several in a row are not a verdict: `/?` is answered,
    and the read goes on."""
    rig = demo_rig_values()
    silent = {f"/fx/9/{band}" for band in ("1k", "1k25", "1k6", "2k", "2k5", "3k15")}
    with UdpDesk(SnapDesk(rig), silent=silent) as desk:
        console = WingConsole("127.0.0.1", port=desk.port, timeout=0.05, window=1)
        replies = [console.get(address) for address in sorted(silent)]
        assert replies == [None] * len(silent)
        assert console.get("/ch/1/name").args, "the desk is still read"
        assert console.gone is None
        assert ("/?", "") in desk.requests          # asked once the run reached three
        console.close()


def test_a_windowed_read_of_a_quiet_desk_ends_in_moments(quick_recheck):
    """The read a Watch pass makes: node dumps and GETs with eight in flight.
    A desk that is gone costs the first batch and the check, not the whole
    reading."""
    with UdpDesk(SnapDesk(demo_rig_values()), quiet_after_writes=0) as desk:
        console = WingConsole("127.0.0.1", port=desk.port, timeout=0.05)
        assert console.window > 1
        started = time.monotonic()
        state = read_console_state(console, bulk=True)
        elapsed = time.monotonic() - started
        console.close()
    assert state.values == {}
    assert state.unreachable.startswith("the desk stopped answering")
    assert elapsed < 5, f"{elapsed:.1f}s to read a desk that is not there"


def test_a_check_slower_than_the_window_does_not_repeat_on_every_request(monkeypatch):
    """At the default timeout the check of a gone desk takes 3 s (three tries
    of 1 s), longer than the 2 s window between checks. Timed from its start,
    every request after it asked again and waited 3 s more: a pass of a few
    hundred requests over a dead desk took minutes. Here the check takes
    0.15 s and the window is 0.1 s."""
    monkeypatch.setattr(console_module, "GONE_RECHECK_SECONDS", 0.1)
    with UdpDesk(SnapDesk(demo_rig_values()), quiet_after_writes=0) as desk:
        console = WingConsole("127.0.0.1", port=desk.port, timeout=0.05, window=1)
        for _ in range(4):
            console.get("/ch/1/name")
        assert console.gone is not None
        asked = len(desk.requests)
        started = time.monotonic()
        for n in range(2, 60):
            assert console.get(f"/ch/{n}/name").is_socket_error
        assert time.monotonic() - started < 0.5
        assert len(desk.requests) - asked <= 3, "the desk was asked /? again and again"
        console.close()


def test_a_reading_the_network_refuses_says_so(monkeypatch):
    with DemoDesk() as desk:
        console = WingConsole("127.0.0.1", port=desk.port, timeout=0.05)

        def refused(self, packet):
            raise OSError(101, "Network is unreachable")

        monkeypatch.setattr(WingConsole, "_send", refused)
        state = read_console_state(console, bulk=True)
        console.close()
    assert state.values == {} and "Network is unreachable" in state.unreachable


# ---------------------------------------------------------------------------
# Watch
# ---------------------------------------------------------------------------

def test_watch_reports_a_desk_that_goes_quiet_and_clears_nothing(quick_recheck):
    """The verifier's run: pass 0 read 6,316 values and 23 findings; the desk
    went quiet; pass 1 took 240 s at a 0.1 s timeout, read nothing and
    cleared all 23. Now pass 1 is W006 and clears nothing, and when the desk
    answers again only W006 clears: the 23 were never gone."""
    with DemoDesk() as desk:
        provider, closer = console_provider_factory(
            "127.0.0.1", port=desk.port, timeout=0.05, clip_detection=False)
        quiet = _quiet_after(desk)
        events = []
        for event in watch(provider, interval=0.0, max_iterations=4, sleep=lambda s: None):
            events.append((event, time.monotonic()))
            if event.iteration == 0:
                quiet["quiet"] = True
            elif event.iteration == 2:
                quiet["quiet"] = False
                time.sleep(0.25)
        closer()

    baseline, gone, still, back = (e for e, _ in events)
    assert baseline.unreachable is None and len(baseline.all_findings) > 5
    assert gone.unreachable.startswith("the desk stopped answering")
    assert [f.rule_id for f in gone.all_findings] == [DESK_UNREACHABLE_RULE_ID]
    assert gone.all_findings[0].severity == "error"
    assert [f.rule_id for f in gone.new_findings] == [DESK_UNREACHABLE_RULE_ID]
    assert gone.cleared_findings == []
    assert still.new_findings == [] and still.cleared_findings == []
    assert events[1][1] - events[0][1] < 10, "a pass over a quiet desk ends in moments"
    assert back.unreachable is None
    assert [f.rule_id for f in back.cleared_findings] == [DESK_UNREACHABLE_RULE_ID]
    assert back.new_findings == []
    assert sorted(f.rule_id for f in back.all_findings) == \
        sorted(f.rule_id for f in baseline.all_findings)


def test_the_watch_page_frame_clears_nothing_while_the_desk_is_gone(quick_recheck):
    with DemoDesk() as desk:
        provider, closer = console_provider_factory(
            "127.0.0.1", port=desk.port, timeout=0.05, clip_detection=False)
        quiet = _quiet_after(desk)
        presenter = _WatchPresenter()
        frames = []
        for event in watch(provider, interval=0.0, max_iterations=3, sleep=lambda s: None):
            frames.append(presenter.payload(event, "a caveat"))
            if event.iteration == 0:
                quiet["quiet"] = True
            elif event.iteration == 1:
                quiet["quiet"] = False
                time.sleep(0.25)
        closer()
    _baseline, gone, back = frames
    assert gone["unreachable"] and gone["coverage_caveat"] is None
    assert [f["rule_id"] for f in gone["all_findings"]] == [DESK_UNREACHABLE_RULE_ID]
    assert gone["cleared_findings"] == []
    assert [f["rule_id"] for f in back["cleared_findings"]] == [DESK_UNREACHABLE_RULE_ID]
    assert back["new_findings"] == []


def test_atoo_audit_of_a_desk_that_goes_quiet_reports_nothing_and_exits_1(
        quick_recheck, monkeypatch, capsys, tmp_path):
    """The same reading under `atoo audit`: no findings, no saved state."""
    from atoo import cli

    with DemoDesk() as desk:
        desk._answer = lambda address, typetag, args, answer=desk._answer: (
            answer(address, typetag, args) if address == "/?" and desk.answered == 0 else None)
        dump = tmp_path / "state.json"
        code = cli.main(["audit", "--console", "127.0.0.1", "--port", str(desk.port),
                         "--timeout", "0.05", "--dump-state", str(dump)])
    out, err = capsys.readouterr()
    assert code == 1
    assert "couldn't read 127.0.0.1: the desk stopped answering" in err
    assert "Audit findings" not in out and not dump.exists()
