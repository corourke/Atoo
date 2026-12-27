"""Stop then Start on the Watch page while a pass is still
reading the desk.

The session used one stop event for every loop and gave up waiting for the
old one after five seconds. Start cleared that event, so a loop still inside
a slow read (a full desk's pass, or a desk going quiet) came back to a
cleared event and ran on beside the new one: two loops polling the desk,
both publishing to the page, and the old one marking the new session
stopped when it ended. Start also waited those five seconds on the server's
event loop.

The desk here is the Demo's: each loop reads it through a provider that can
be held inside a read, as a slow pass is.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time

from atoo.webui import WatchSession, demo_provider_factory


class _HeldDesk:
    """A provider over the Demo's rig whose reads can be held open.

    Counts the reads in progress across every `_HeldDesk` sharing `inside`,
    so a test can tell whether two loops ever read at once."""

    def __init__(self, inside: list[int], most: list[int], lock: threading.Lock) -> None:
        self._provider, _ = demo_provider_factory()
        self.release = threading.Event()
        self.release.set()
        self.reading = threading.Event()
        self.reads = 0
        self.closed = False
        self._inside, self._most, self._lock = inside, most, lock

    def factory(self):
        return self.read, self.close

    def read(self):
        with self._lock:
            self._inside[0] += 1
            self._most[0] = max(self._most[0], self._inside[0])
        try:
            self.reads += 1
            self.reading.set()
            self.release.wait()
            return self._provider()
        finally:
            with self._lock:
                self._inside[0] -= 1

    def close(self) -> None:
        self.closed = True


def _until(condition, seconds: float = 5.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return condition()


def test_start_during_a_slow_pass_leaves_one_loop_reading_the_desk():
    inside, most, lock = [0], [0], threading.Lock()
    old = _HeldDesk(inside, most, lock)
    new = _HeldDesk(inside, most, lock)
    session = WatchSession()
    loop = asyncio.new_event_loop()
    sent_by: list[tuple[int, dict]] = []
    send = session._send

    def recording_send(payload):
        sent_by.append((threading.get_ident(), payload))
        send(payload)

    session._send = recording_send
    try:
        session.start(loop, old.factory, 0.01, "first")
        assert _until(lambda: old.reads >= 2), "the first loop never read twice"
        old_thread = session._thread
        # Hold the first loop inside a read, as a long pass is, then Stop
        # and Start again.
        old.reading.clear()
        old.release.clear()
        assert _until(old.reading.is_set)
        session.stop()
        # Stop closed the first session's log (Save findings straight after
        # finds its footer), and the read still finishing adds nothing to it.
        first_log = session._findings_sink

        began = time.monotonic()
        session.start(loop, new.factory, 0.01, "second")
        took = time.monotonic() - began
        assert took < 1.0, f"Start waited {took:.1f}s for the old loop"
        assert session.running

        # The new loop does not read while the old one is still reading.
        time.sleep(0.3)
        assert new.reads == 0, "the new loop read the desk beside the old one"

        # The old read finishes: the old loop ends, without reading again.
        old_reads = old.reads
        sent_before = len(sent_by)
        old.release.set()
        old_thread.join(timeout=5)
        assert not old_thread.is_alive(), "the old loop ran on after Start"
        assert old.reads == old_reads
        assert old.closed

        # The new session is still running, and the new loop reads.
        assert session.running, "the old loop marked the new session stopped"
        assert _until(lambda: new.reads >= 3), "the new loop never read"
        assert most[0] == 1, "two loops read the desk at once"

        # Nothing the old loop finished after Stop reached the page.
        assert not [p for ident, p in sent_by[sent_before:] if ident == old_thread.ident]
        assert session._thread is not old_thread
        lines = [json.loads(line) for line in first_log.getvalue().splitlines()]
        assert lines[-1]["type"] == "footer"
        assert [line["type"] for line in lines].count("footer") == 1
    finally:
        old.release.set()
        new.release.set()
        session.stop()
        loop.close()


def test_stop_while_the_next_loop_waits_for_the_old_one_opens_nothing():
    """Start, then Stop again before the old loop's read has ended: the
    waiting loop never opens the desk."""
    inside, most, lock = [0], [0], threading.Lock()
    old = _HeldDesk(inside, most, lock)
    opened = threading.Event()

    def never(*_a):
        opened.set()
        raise AssertionError("the stopped loop opened the desk")

    session = WatchSession()
    loop = asyncio.new_event_loop()
    try:
        session.start(loop, old.factory, 0.01, "first")
        assert _until(lambda: old.reads >= 1)
        old_thread = session._thread
        old.reading.clear()
        old.release.clear()
        assert _until(old.reading.is_set)
        session.start(loop, never, 0.01, "second")
        waiting = session._thread
        began = time.monotonic()
        session.stop()
        assert time.monotonic() - began < 1.0
        assert not session.running
        old.release.set()
        old_thread.join(timeout=5)
        waiting.join(timeout=5)
        assert not waiting.is_alive()
        assert not opened.is_set()
        assert not session.running
    finally:
        old.release.set()
        session.stop()
        loop.close()


def test_start_answers_the_page_at_once_while_an_old_pass_reads():
    """`POST /api/watch/start` used to hold the server's event loop for
    up to five seconds while it waited for the old loop."""
    inside, most, lock = [0], [0], threading.Lock()
    old = _HeldDesk(inside, most, lock)
    session = WatchSession()
    loop = asyncio.new_event_loop()
    try:
        session.start(loop, old.factory, 0.01, "first")
        assert _until(lambda: old.reads >= 1)
        old.reading.clear()
        old.release.clear()
        assert _until(old.reading.is_set)
        began = time.monotonic()
        session.start(loop, demo_provider_factory, 0.01, "Demo")
        assert time.monotonic() - began < 1.0
    finally:
        old.release.set()
        session.stop()
        loop.close()
