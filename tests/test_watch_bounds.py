"""A Watch left running for days does not grow the
server's memory without end.

The page's in-memory findings log (its Save findings) keeps the header, the
baseline pass and the last lines, with one `omitted` line between; the file
`atoo watch --findings-log` writes is never cut. Each tab's queue of frames
is bounded: a tab that stops reading loses its oldest frames, and every frame
is the whole state, so it catches up with the newest.
"""

from __future__ import annotations

import asyncio
import json
import time

from atoo import findings_log
from atoo.webui import SUBSCRIBER_BACKLOG, WatchSession, _offer, demo_provider_factory


def _lines(text: str) -> list[dict]:
    return [json.loads(line) for line in text.splitlines()]


def test_the_log_keeps_its_head_and_its_last_lines():
    sink = findings_log.RecentLines(keep=3)
    sink.write(json.dumps({"type": "header"}) + "\n")
    for n in range(10):
        sink.write(json.dumps({"type": "pass", "pass": n}) + "\n")
    sink.write(json.dumps({"type": "footer"}) + "\n")
    lines = _lines(sink.getvalue())
    assert [line["type"] for line in lines] == ["header", "pass", "omitted", "pass", "pass",
                                                "footer"]
    assert lines[1]["pass"] == 0                       # the baseline is kept
    assert lines[2]["lines"] == 7
    assert [line["pass"] for line in lines[3:5]] == [8, 9]


def test_a_short_session_is_kept_whole():
    sink = findings_log.RecentLines(keep=50)
    for n in range(5):
        sink.write(json.dumps({"type": "pass", "pass": n}) + "\n")
    assert "omitted" not in sink.getvalue()
    assert len(_lines(sink.getvalue())) == 5


def test_a_long_watch_on_the_page_keeps_a_bounded_log(monkeypatch):
    monkeypatch.setattr(findings_log.RecentLines, "KEEP", 4)
    session = WatchSession()
    loop = asyncio.new_event_loop()
    try:
        session.start(loop, demo_provider_factory, 0.01, "Demo")
        deadline = time.monotonic() + 20
        while session._readings < 12 and time.monotonic() < deadline:
            time.sleep(0.02)
        session.stop()
    finally:
        loop.close()
    lines = _lines(session.findings_text())
    assert lines[0]["type"] == "header" and lines[1].get("baseline") is True
    assert lines[2]["type"] == "omitted" and lines[2]["lines"] >= 1
    assert lines[-1]["type"] == "footer"
    assert len(lines) == 2 + 1 + 4


def test_a_tab_that_falls_behind_loses_its_oldest_frames():
    loop = asyncio.new_event_loop()
    try:
        session = WatchSession()
        q = session.subscribe(loop)
        assert q.maxsize == SUBSCRIBER_BACKLOG
        small: asyncio.Queue = asyncio.Queue(maxsize=2)
        for n in range(5):
            _offer(small, {"n": n})
        assert [small.get_nowait()["n"] for _ in range(2)] == [3, 4]
    finally:
        loop.close()
