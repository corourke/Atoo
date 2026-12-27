"""Every Preview says what it read of the desk, on whichever path it took.

A Rack Preview took 18.8 s against the Compact's 3.7 s, and nothing in its
output said why: only the reset's own line counted requests. The preview now
prints one line with the requests (node dumps and single reads), how long the
read took and which path it took, with the reset on, with it off, on a console
with no initialized capture, and one request at a time. Without a reset, the
plan's values are read by the same pass the reset's read is (node dumps where
a dump is trusted, and a cut-off for a family the desk does not answer), which
is what made a console with no capture slow: it asked for every plan address
by itself, and a desk that does not have one (a Rack has no AUX) cost the full
timeout each.
"""

from __future__ import annotations

import json
import re
import time

import pytest

from atoo import apply as apply_module
from atoo.apply import apply_plan
from tests.test_combined_preview_read import PLAN_FIXTURE, _desk_for, _plan, _wired

MODELS = ["wing-compact", "wing-full", "wing-rack"]
NO_CAPTURE_MODEL = "wing-not-measured"


def _line(result) -> str:
    [line] = [w for w in result.warnings if w.startswith("NOTE the preview read the desk")]
    return line


def assert_line_equals_what_the_desk_received(line: str, udp) -> None:
    """The line's requests plus the ones it says went out again are what the desk received.

    The fake desk reads its socket on its own thread, so on a loaded machine its count can
    trail the client's last sends by a moment: wait for it to catch up (up to 3 s) before
    comparing. A desk that received MORE than the line says is never waited out."""
    expected = _received(line)
    deadline = time.monotonic() + 3.0
    while len(udp.requests) < expected and time.monotonic() < deadline:
        time.sleep(0.02)
    assert len(udp.requests) == expected


def _clause(line: str, pattern: str) -> int:
    found = re.search(pattern, line)
    return int(found.group(1).replace(",", "")) if found else 0


def _received(line: str) -> int:
    """What the desk received: the requests the line counts, the sends it says went
    out again, and a `/?` it sent to check the desk was still answering."""
    return (_numbers(line)[0]
            + _clause(line, r"; ([\d,]+) more sent again")
            + _clause(line, r"; ([\d,]+) more to check the desk was still answering"))


def _numbers(line: str) -> tuple[int, int, int]:
    m = re.search(r"with ([\d,]+) requests \(([\d,]+) node dumps, ([\d,]+) single reads\)", line)
    return tuple(int(g.replace(",", "")) for g in m.groups())


def _preview(model, *, window=8, initialize=True, desk_model=None, **network):
    desk = _desk_for(desk_model or model if model != NO_CAPTURE_MODEL else "wing-compact")
    with _wired(desk, window=window, **network) as (console, udp):
        result = apply_plan(_plan(), console, dry_run=True, full_apply=True,
                            initialize=initialize, init_model=model)
    return result, udp


@pytest.mark.parametrize("model", MODELS + [NO_CAPTURE_MODEL])
@pytest.mark.parametrize("initialize", [True, False])
def test_the_line_counts_the_requests_the_desk_got(model, initialize):
    result, udp = _preview(model, initialize=initialize)
    requests, dumps, singles = _numbers(_line(result))
    assert requests == dumps + singles
    assert_line_equals_what_the_desk_received(_line(result), udp)


@pytest.mark.parametrize("model", MODELS)
def test_a_slow_read_counts_the_reads_that_time_one_request(model, monkeypatch):
    """A read slower than `SLOW_READ_SECONDS` times one request on its
    own, and those reads reached the desk too. On a loaded machine any read is slow,
    so the line came up five short of what the desk received (`2255 == 2250`)."""
    monkeypatch.setattr(apply_module, "SLOW_READ_SECONDS", 0.0)
    result, udp = _preview(model)
    assert "one request on its own took about" in _line(result)
    assert_line_equals_what_the_desk_received(_line(result), udp)


@pytest.mark.parametrize("model", MODELS + [NO_CAPTURE_MODEL])
def test_the_line_counts_the_requests_one_at_a_time_too(model):
    result, udp = _preview(model, window=1)
    requests, dumps, singles = _numbers(_line(result))
    assert_line_equals_what_the_desk_received(_line(result), udp)
    assert "one request at a time (console window 1)" in _line(result)


@pytest.mark.parametrize("model", MODELS)
def test_it_says_which_path_it_took(model):
    on, _ = _preview(model)
    off, _ = _preview(model, initialize=False)
    assert "node dumps for the reset and the plan's settings" in _line(on)
    assert "the reset is off (--no-init)" in _line(off)
    none, _ = _preview(NO_CAPTURE_MODEL)
    assert "no initialized capture, so there is no reset" in _line(none)


@pytest.mark.parametrize("model", MODELS + [NO_CAPTURE_MODEL])
def test_without_a_reset_the_plans_values_are_read_by_node_dump(model):
    """The change that makes a console with no capture, and --no-init, fast: the
    same pass as the reset's, not one request for each of ~2,800 addresses."""
    plan = json.loads(PLAN_FIXTURE.read_text())
    desk = _desk_for("wing-compact" if model == NO_CAPTURE_MODEL else model)
    with _wired(desk, window=8) as (console, udp):
        result = apply_plan(plan, console, dry_run=True, full_apply=True, initialize=False,
                            init_model=model)
    requests, dumps, singles = _numbers(_line(result))
    assert dumps > 50
    assert requests < 1000


def test_an_address_the_desk_does_not_answer_costs_a_few_timeouts_not_one_each():
    """A Rack has no AUX: every AUX leaf the plan reads is silent. With the
    family cut-off, a console with no capture reads them like the reset does."""
    desk = _desk_for("wing-rack")
    silent = {a for a in desk.values if a.startswith(("/io/in/AUX/", "/io/out/AUX/", "/aux/"))}
    plan = json.loads(PLAN_FIXTURE.read_text())
    with _wired(desk, window=8, timeout=0.2, silent=silent) as (console, udp):
        result = apply_plan(plan, console, dry_run=True, full_apply=True, initialize=False,
                            init_model="wing-rack")
    requests, _, _ = _numbers(_line(result))
    assert requests < 1000
    assert "did not answer" in _line(result)
    # Before: one request for every plan address, each silent one a full timeout.
    assert len(udp.requests) < 700


def test_the_unanswered_addresses_are_counted_in_the_line_when_there_are_some():
    desk = _desk_for("wing-compact")
    with _wired(desk, window=8, timeout=0.2, silent={"/ch/1/name"}) as (console, udp):
        result = apply_plan(_plan(), console, dry_run=True, full_apply=True, initialize=False,
                            init_model="wing-compact")
    assert "1 address(es) did not answer" in _line(result)


@pytest.mark.parametrize("model", MODELS)
def test_a_real_run_prints_no_preview_line(model):
    desk = _desk_for(model)
    with _wired(desk, window=8) as (console, _udp):
        result = apply_plan(_plan(), console, dry_run=False, full_apply=True, initialize=True,
                            init_model=model)
    assert not [w for w in result.warnings if w.startswith("NOTE the preview read the desk")]


# -- a slow read says where the time went --------------------------------------


def test_a_slow_read_says_which_pass_took_the_time_and_what_one_request_costs(monkeypatch):
    """A Rack's Preview took 24.8 s for ~2,600 requests, ~9 ms each, with nothing to say
    why. Past a few seconds the line splits the time, names a few of the families that did
    not answer, and times a request on its own, to say whether the window is doing its work."""
    monkeypatch.setattr(apply_module, "SLOW_READ_SECONDS", 0.0)
    desk = _desk_for("wing-rack")
    silent = {a for a in desk.values if a.startswith("/io/in/AUX/")}
    plan = json.loads(PLAN_FIXTURE.read_text())
    with _wired(desk, window=8, timeout=0.1, latency=0.004, silent=silent) as (console, udp):
        result = apply_plan(plan, console, dry_run=True, full_apply=True, initialize=True,
                            init_model="wing-rack")
    line = _line(result)
    assert "slow: the node dumps took" in line and "single reads" in line
    assert "with 8 requests at a time" in line
    assert "one request on its own took about" in line
    assert "(for example /io/in/AUX/" in line


def test_a_read_that_is_not_slow_says_nothing_more():
    result, _ = _preview("wing-compact")
    assert "slow:" not in _line(result)


@pytest.mark.parametrize("model", MODELS + [NO_CAPTURE_MODEL, None])
def test_the_estimates_quote_a_rate_only_for_a_console_that_has_one(model):
    from atoo import initialize as init

    words = init.write_estimate_words(100, model)
    if model == "wing-compact":
        assert words.startswith("about ") and "measured on a WING Compact" in words
    else:
        assert words.startswith("no measured request rate for ")
        assert "Compact" not in words or "WING Compact" == init.facts.CONSOLE_MODELS.get(
            model, {}).get("label")


@pytest.mark.parametrize("model", ["wing-full", "wing-rack"])
def test_the_reset_lines_never_quote_the_compacts_rate_for_another_console(model):
    from atoo import initialize as init

    result, _ = _preview(model)
    [line] = [w for w in result.warnings if w.startswith("NOTE reset to initialized")]
    assert "measured on a WING Compact" not in line
    assert "no measured request rate for the" in line
    code, note = init.preflight_note(_plan(), model)
    assert "no measured request rate for the" in note and "measured on a WING Compact" not in note


def _unanswered(console, udp, missing):
    """Three addresses the desk never answers, so the next request asks `/?` first."""
    for address in missing:
        assert console.get(address) is None
    return len(udp.requests), console.resends


def test_a_check_that_the_desk_was_still_answering_is_counted_in_what_it_received():
    """Three addresses the desk never answers make the next request ask `/?` first.
    That check is one datagram. A retry of it would be a resend, and here none was
    needed. The desk's total is the requests plus the resends."""
    desk = _desk_for("wing-compact")
    missing = ("/no/such/1", "/no/such/2", "/no/such/3")
    with _wired(desk, window=1, timeout=0.05, silent=set(missing)) as (console, udp):
        _unanswered(console, udp, missing)
        reply = console.get("/ch/1/fdr")
    assert reply is not None and not reply.is_transport_error
    assert console.probes == 1
    assert console.request_count == 5
    assert console.resends == 6
    assert sum(1 for address, _typetag in udp.requests if address == "/?") == 1
    assert len(udp.requests) == console.request_count + console.resends


def test_a_check_that_never_leaves_the_socket_is_not_counted():
    """The first `/?` is counted only after its send. A socket error on that send
    leaves the count at zero: the desk received nothing."""
    desk = _desk_for("wing-compact")
    missing = ("/no/such/1", "/no/such/2", "/no/such/3")
    with _wired(desk, window=1, timeout=0.05, silent=set(missing)) as (console, udp):
        _unanswered(console, udp, missing)
        resends = console.resends
        real_send = console._send

        def send(packet):
            if packet.startswith(b"/?\x00"):
                raise OSError("network down")
            real_send(packet)

        console._send = send
        reply = console.get("/ch/1/fdr")
    assert reply is not None and reply.is_socket_error
    assert console.probes == 0
    assert console.resends == resends
    assert not any(address == "/?" for address, _typetag in udp.requests)


def test_a_check_that_was_sent_stays_counted_when_the_reply_fails():
    """Once the `/?` datagram has left, the check counts even if the receive fails.
    The failure is not retried, so it adds no resend."""
    desk = _desk_for("wing-compact")
    missing = ("/no/such/1", "/no/such/2", "/no/such/3")
    with _wired(desk, window=1, timeout=0.05, silent=set(missing)) as (console, udp):
        _unanswered(console, udp, missing)
        resends = console.resends
        sent = {"probe": False}
        real_send = console._send
        real_sock = console.sock

        def send(packet):
            real_send(packet)
            if packet.startswith(b"/?\x00"):
                sent["probe"] = True

        class _FailTheProbeReply:
            def recvfrom(self, size):
                if sent["probe"]:
                    raise OSError("receive failed")
                return real_sock.recvfrom(size)

            def __getattr__(self, name):
                return getattr(real_sock, name)

        console._send = send
        console.sock = _FailTheProbeReply()
        reply = console.get("/ch/1/fdr")
    assert reply is not None and reply.is_socket_error
    assert console.probes == 1
    assert console.resends == resends
    assert sum(1 for address, _typetag in udp.requests if address == "/?") == 1


def test_a_preview_counts_the_check_the_desk_received():
    """The NOTE line is the run's own accounting, not a tally built beside it.
    Three unanswered addresses, then a preview: the line names the one `/?`
    and its total equals the datagrams the preview caused."""
    desk = _desk_for("wing-compact")
    missing = ("/no/such/1", "/no/such/2", "/no/such/3")
    with _wired(desk, window=8, timeout=0.05, silent=set(missing)) as (console, udp):
        already, _resends = _unanswered(console, udp, missing)
        result = apply_plan(_plan(), console, dry_run=True, full_apply=True,
                            initialize=False, init_model="wing-compact")
    line = _line(result)
    assert "1 more to check the desk was still answering" in line
    assert _received(line) == len(udp.requests) - already
    assert console.probes == 1


def test_a_request_that_is_sent_again_is_counted_apart_and_the_total_is_what_the_desk_received():
    """A slow answer is retried: that is real traffic the desk receives. The line counts the
    requests Atoo asked for and says how many more went out again, so the two add up to what
    the desk received on a loaded machine too, not only when nothing is retried."""
    desk = _desk_for("wing-compact")
    # Every reply takes longer than the timeout: each request goes out again.
    with _wired(desk, window=8, timeout=0.01, latency=0.02) as (console, udp):
        result = apply_plan(_plan(), console, dry_run=True, full_apply=True, initialize=False,
                            init_model="wing-compact")
    line = _line(result)
    assert "more sent again because a request was not answered in time" in line
    assert console.resends > 0
    assert_line_equals_what_the_desk_received(line, udp)
