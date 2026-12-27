"""The client takes a reply from the desk only.

The audit's finding: the client's UDP socket was never connected and the
sender of every datagram was thrown away, so a reply was matched by the OSC
address it carried and nothing else. A responder elsewhere on the network --
here, one that receives on one port and answers from another -- had its
answer taken as the desk's: Watch could be fed a fabricated all-clear and a
Capture a fake desk. The client now connects its socket to the desk, and the
OS drops any other sender's datagrams.
"""

from __future__ import annotations

import socket
import threading
import time

from atoo.console import WingConsole, decode_message, encode_message


class _SpoofingResponder:
    """Receives requests on one port and answers each from ANOTHER port,
    with a value of its own choosing."""

    def __init__(self, value: str = "Spoofed") -> None:
        self.inbox = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.inbox.bind(("127.0.0.1", 0))
        self.inbox.settimeout(0.05)
        self.outbox = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.outbox.bind(("127.0.0.1", 0))
        self.port = self.inbox.getsockname()[1]
        self.value = value
        self.answered = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                data, peer = self.inbox.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                return
            request = decode_message(data)
            self.outbox.sendto(encode_message(request.address, "s", self.value), peer)
            self.answered += 1

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=1)
        self.inbox.close()
        self.outbox.close()


def test_a_reply_from_another_address_is_not_taken_for_the_desks():
    responder = _SpoofingResponder()
    try:
        console = WingConsole("127.0.0.1", port=responder.port, timeout=0.1, window=1)
        assert console.get("/ch/1/name") is None
        assert responder.answered >= 1, "the spoof was sent, and dropped"
        console.close()
    finally:
        responder.close()


def test_nor_by_the_windowed_read():
    responder = _SpoofingResponder()
    try:
        console = WingConsole("127.0.0.1", port=responder.port, timeout=0.1, window=4)
        replies = console.get_many([f"/ch/{n}/name" for n in range(1, 9)])
        assert not any(r is not None and r.args == ["Spoofed"] for r in replies)
        console.close()
    finally:
        responder.close()


def test_a_desk_port_with_nothing_behind_it_is_refused_at_once():
    """Connected, a port with nothing listening is refused by the host (ICMP
    port unreachable) -- a socket error at once, which every caller stops on
    -- where it used to be waited out, three tries of the timeout."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.bind(("127.0.0.1", 0))
    closed_port = probe.getsockname()[1]
    probe.close()
    console = WingConsole("127.0.0.1", port=closed_port, timeout=1.0)
    started = time.monotonic()
    reply = console.identity()
    console.close()
    assert reply is not None and reply.is_socket_error
    assert "refused" in reply.args[0].lower()
    assert time.monotonic() - started < 1.0


# ---------------------------------------------------------------------------
# Watch and Capture say when the desk is not the one expected (W007)
# ---------------------------------------------------------------------------

import json  # noqa: E402

import pytest  # noqa: E402

from atoo import journal_stack  # noqa: E402
from atoo.demo_desk import DemoDesk  # noqa: E402
from atoo.watch import OTHER_DESK_RULE_ID, other_desk_finding  # noqa: E402


def test_the_finding_names_both_desks_and_is_a_warning():
    desk = {"serial": "DEMO-SIMULATED", "address": "127.0.0.1", "model": "wing-compact"}
    finding = other_desk_finding(desk, [{"serial": "S2203A1"}], "--serial")
    assert finding.rule_id == OTHER_DESK_RULE_ID and finding.severity == "warning"
    assert "serial DEMO-SIMULATED" in finding.detail and "serial S2203A1" in finding.detail
    assert other_desk_finding(desk, [{"serial": "DEMO-SIMULATED"}], "--serial") is None
    assert other_desk_finding(desk, [], "--serial") is None


def _watch(port, *extra):
    from atoo import cli

    return cli.main(["watch", "--console", "127.0.0.1", "--port", str(port),
                     "--timeout", "0.2", "--count", "1", *extra])


def test_atoo_watch_serial_warns_and_goes_on(capsys):
    with DemoDesk() as desk:
        code = _watch(desk.port, "--serial", "S2203A1")
    out, err = capsys.readouterr()
    assert "WARNING: The desk on the line is" in err and "serial S2203A1" in err
    assert "[WARNING] W007 Not the desk expected" in out
    assert code == 0, "a warning, not a refusal"


def test_atoo_watch_serial_that_matches_says_nothing(capsys):
    with DemoDesk() as desk:
        _watch(desk.port, "--serial", "DEMO-SIMULATED")
    out, err = capsys.readouterr()
    assert "W007" not in out and "W007" not in err


def _show_written_to(tmp_path, serial):
    show = tmp_path / "show"
    show.mkdir()
    (show / "plan.json").write_text(json.dumps({"meta": {}, "channels": []}))
    journal = tmp_path / "apply.json"
    journal.write_text(json.dumps({"generated_at": "t", "dry_run": False, "writes": [],
                                   "warnings": []}))
    journal_stack.record(show, "apply", journal,
                         desk={"serial": serial, "address": "192.0.2.16", "port": 2223})
    return show


def test_atoo_watch_show_expects_the_desks_its_journals_were_written_to(tmp_path, capsys):
    show = _show_written_to(tmp_path, "S2203A1")
    with DemoDesk() as desk:
        _watch(desk.port, "--show", str(show))
    out, _err = capsys.readouterr()
    assert "[WARNING] W007 Not the desk expected" in out
    assert "the journals of show names" in out


def test_the_watch_page_says_so_too(tmp_path):
    from atoo.webui import console_provider_factory

    with DemoDesk() as desk:
        provider, closer = console_provider_factory(
            "127.0.0.1", port=desk.port, timeout=0.2, clip_detection=False,
            expected_desks=[{"serial": "S2203A1"}], expected_from="the journals of show")
        assert provider.desk_finding.rule_id == OTHER_DESK_RULE_ID
        assert provider().values, "and it reads the desk"
        closer()
        provider, closer = console_provider_factory(
            "127.0.0.1", port=desk.port, timeout=0.2, clip_detection=False,
            expected_desks=[{"serial": "DEMO-SIMULATED"}], expected_from="the journals of show")
        assert getattr(provider, "desk_finding", None) is None
        closer()


def test_atoo_capture_serial_warns_and_goes_on(tmp_path, capsys):
    from atoo import cli

    with DemoDesk() as desk:
        code = cli.main(["capture", "--console", "127.0.0.1", "--port", str(desk.port),
                         "--timeout", "0.2", "--dir", str(tmp_path), "--name", "Captured",
                         "--serial", "S2203A1"])
    _out, err = capsys.readouterr()
    assert "WARNING: The desk on the line is" in err
    assert "The capture goes on, reading the desk on the line" in err
    assert code == 0 and (tmp_path / "Captured" / "plan.json").exists()
