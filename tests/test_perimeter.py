"""The web UI's perimeter is default-deny.

Every route, GETs and the live feed included, refuses a `Host` that is not
this machine's address or an IP address; and a client that is not this
laptop reaches only the read-only Watch page: the page, its
files, the status and watch-conditions reads, and the live feed. Each write
under the Setup prefixes also keeps its own check, the second wall. The
routes are walked from the app itself, so a route added later is covered
without being listed here.
"""

from __future__ import annotations

import inspect
import threading

import pytest

from conftest import require_fastapi_testclient  # noqa: E402

fastapi_testclient = require_fastapi_testclient()

from atoo import perimeter  # noqa: E402
from atoo.webui import create_app  # noqa: E402

LAN = {"client": ("203.0.113.20", 5000), "headers": {"host": "203.0.113.5:8420"}}
REBINDING = {"client": ("127.0.0.1", 5000), "headers": {"host": "atoo.example:8420"}}


def _http_routes(app):
    """Every (method, path) the app answers over HTTP, the static mount as
    one of its files."""
    out = []
    for route in app.routes:
        if type(route).__name__ == "Mount":
            out.append(("GET", route.path + "/shell.js"))
            continue
        for method in sorted(getattr(route, "methods", None) or []):
            if method != "HEAD":
                out.append((method, route.path))
    return out


@pytest.mark.parametrize("where", ["lan", "rebinding"])
def test_every_route_but_read_only_watch_refuses_another_machine_or_name(where):
    app = create_app()
    kwargs = LAN if where == "lan" else REBINDING
    with fastapi_testclient.TestClient(app, **kwargs) as c:
        for method, path in _http_routes(app):
            r = c.request(method, path, json={} if method != "GET" else None)
            allowed = where == "lan" and perimeter.lan_allowed(method, path)
            if allowed:
                assert r.status_code != 403, (method, path, r.text)
            else:
                assert r.status_code == 403, (method, path, r.status_code)
                assert "answers only" in r.json()["error"], (method, path)


def test_the_lan_allowlist_is_read_only_watch():
    assert {(m, p) for m, p in perimeter.LAN_ALLOWED if m not in ("HEAD",)} == {
        ("GET", "/"), ("GET", "/static/"), ("GET", "/favicon.ico"), ("GET", "/api/status"),
        ("GET", "/api/watch-conditions"), ("GET", "/api/watch/findings-log"),
        ("WS", "/ws/watch")}


def test_the_live_feed_answers_a_phone_and_refuses_another_name_or_site():
    from starlette.websockets import WebSocketDisconnect

    app = create_app()
    with fastapi_testclient.TestClient(app, **LAN) as phone:
        with phone.websocket_connect("ws://203.0.113.5:8420/ws/watch",
                                     headers={"origin": "http://203.0.113.5:8420"}) as ws:
            assert ws is not None
    with fastapi_testclient.TestClient(app, **REBINDING) as c:
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect("ws://atoo.example:8420/ws/watch"):
                pass
    with fastapi_testclient.TestClient(app) as laptop:
        with pytest.raises(WebSocketDisconnect):
            with laptop.websocket_connect("/ws/watch",
                                          headers={"origin": "http://elsewhere.example"}):
                pass
        with laptop.websocket_connect("/ws/watch",
                                      headers={"origin": "http://127.0.0.1:8420"}) as ws:
            assert ws is not None


@pytest.mark.parametrize("host, allowed", [
    ("127.0.0.1:8420", True), ("localhost:8420", True), ("[::1]:8420", True),
    ("198.51.100.20:8420", True), ("[fe80::1]:8420", True),
    ("atoo.example:8420", False), ("localhost.attacker.example", False), ("", False),
])
def test_the_host_check(host, allowed):
    assert perimeter.host_allowed(host or None) is allowed


SETUP_PREFIXES = ("/api/build", "/api/apply", "/api/patch", "/api/undo", "/api/capture",
                  "/api/console", "/api/ping", "/api/watch", "/api/bundle", "/api/fs",
                  "/api/plan", "/api/config")


def test_every_write_keeps_its_own_check():
    """The second wall: a handler that writes checks the client itself, so a
    perimeter that is taken away or misconfigured does not open it."""
    app = create_app()
    unguarded = []
    for route in app.routes:
        methods = set(getattr(route, "methods", None) or [])
        if not methods - {"GET", "HEAD"} or not route.path.startswith(SETUP_PREFIXES):
            continue
        source = inspect.getsource(route.endpoint)
        if not any(g in source for g in ("_setup_only(", "_local_only(",
                                         "_local_only_unless_loaded(")):
            unguarded.append(route.path)
    assert unguarded == []


# --- the guards the audit found missing ------------------------------------

@pytest.fixture
def show(tmp_path):
    import test_webui as webui_tests

    directory = webui_tests._build_bundle(tmp_path)
    (directory / "plan.json").write_text("{}")
    (directory / "plan.previous.json").write_text("{}")
    app = create_app(initial_bundle=str(directory))
    with fastapi_testclient.TestClient(app) as c:
        c.directory = directory
        yield c


def test_back_out_from_a_page_showing_another_show_restores_nothing(show, tmp_path):
    r = show.post("/api/build/plan/back-out", json={"expected_bundle": str(tmp_path / "other")})
    assert r.status_code == 409 and r.json()["stale"] == "bundle"
    assert (show.directory / "plan.previous.json").exists()
    r = show.post("/api/build/plan/back-out")
    assert r.status_code == 409 and "does not say which show bundle" in r.json()["error"]
    assert (show.directory / "plan.previous.json").exists()


def test_keeping_a_change_from_a_page_showing_another_show_writes_nothing(show, tmp_path):
    source = inspect.getsource(create_app)
    keep = source[source.index('@app.post("/api/patch/promote")'):]
    keep = keep[:keep.index("@app.", 10)]
    assert '_stale_editor(req.expected_bundle, show, "Nothing was kept")' in keep
    assert "with save_lock:" in keep and "_build_in_flight(True)" in keep


def test_a_live_capture_waits_for_the_desk(tmp_path):
    from test_webui import SEEDED_CONSOLE

    app = create_app(initial_console=dict(SEEDED_CONSOLE))
    with fastapi_testclient.TestClient(app) as c:
        lock: threading.Lock = app.state.console_lock
        assert lock.acquire(blocking=False)
        try:
            r = c.post("/api/capture", json={"source": "console", "folder": str(tmp_path / "x")})
        finally:
            lock.release()
    assert r.status_code == 409 and "the desk is busy" in r.json()["error"]
    assert not (tmp_path / "x").exists()


def test_the_page_sends_the_show_it_shows_with_back_out_and_keep():
    with fastapi_testclient.TestClient(create_app()) as c:
        setup = c.get("/static/setup.js").text
        apply_js = c.get("/static/apply.js").text
    back_out = setup[setup.index('fetch("/api/build/plan/back-out"'):][:300]
    assert "expected_bundle: SP.bundle() ? SP.bundle().directory : null" in back_out
    keep = apply_js[apply_js.index('fetch("/api/patch/promote"'):][:300]
    assert "expected_bundle: bundleShown()" in keep


# --- a request body is capped ---------------------------------

def test_a_body_over_the_cap_is_refused_unread():
    with fastapi_testclient.TestClient(create_app()) as c:
        r = c.post("/api/watch-conditions/check", content=b"x",
                   headers={"content-type": "application/json",
                            "content-length": str(perimeter.MAX_BODY + 1)})
    assert r.status_code == 413
    assert r.json()["error"].startswith("refused: the request is larger than the 4 MB")


def test_a_chunked_body_is_read_up_to_the_cap_and_refused_there():
    def chunks(total):
        sent = 0
        while sent < total:
            piece = min(64 * 1024, total - sent)
            sent += piece
            yield b" " * piece

    with fastapi_testclient.TestClient(create_app()) as c:
        r = c.post("/api/watch-conditions/check", content=chunks(perimeter.MAX_BODY + 1),
                   headers={"content-type": "application/json"})
        assert r.status_code == 413
        small = c.post("/api/watch-conditions/check",
                       content=(b'{"watch_conditions": []}' for _ in range(1)),
                       headers={"content-type": "application/json"})
        assert small.status_code == 200, small.text


def test_a_body_under_the_cap_reaches_its_route():
    with fastapi_testclient.TestClient(create_app()) as c:
        r = c.post("/api/watch-conditions/check", json={"watch_conditions": []})
    assert r.status_code == 200


# --- the page opened from another machine is Watch alone ------

def _startup(page: str) -> dict:
    import json

    start = page.index('<script id="initial-shell" type="application/json">')
    blob = page[page.index(">", start) + 1:page.index("</script>", start)]
    return json.loads(blob)


def test_the_page_knows_when_it_is_opened_from_another_machine():
    app = create_app()
    with fastapi_testclient.TestClient(app, **LAN) as phone:
        assert _startup(phone.get("/").text)["remote"] is True
    with fastapi_testclient.TestClient(app) as laptop:
        assert _startup(laptop.get("/").text)["remote"] is False
        js = laptop.get("/static/shell.js").text
        css = laptop.get("/static/styles.css").text
        html = laptop.get("/").text
    assert 'document.body.classList.add("is-remote");' in js
    assert 'if (remote) return "watch";' in js
    rule = css[css.index("body.is-remote :is("):]
    rule = rule[:rule.index("}")]
    for control in ("#nav-build", "#nav-apply", "#console-change-btn", "#ping-btn",
                    "#start-btn", "#stop-btn", "#watch-virtual", "#wc-save-btn"):
        assert control in rule, control
    assert "display: none !important;" in rule
    assert 'id="watch-remote-note" hidden>Watching from another machine, read-only.' in html


# --- what a LAN client reads is Watch, not the show's files ----

CONVENTIONS_LINE = "Every choir mic gets the Choir Cond preset, house rule 7Q."


@pytest.fixture
def church_show(tmp_path):
    import copy
    from pathlib import Path

    from atoo import capture
    from atoo.snapshot import load_snapshot

    snap = Path(__file__).parent / "fixtures" / "church-full-2026-10-24.snap"
    state = capture.state_from_snap(load_snapshot(str(snap)), "wing-full")
    result = capture.capture_desk(state, console_model="wing-full", made_from="snap",
                                  captured="2026-10-24", snapshot="captures/church.snap")
    directory = tmp_path / "church"
    capture.write_bundle(copy.deepcopy(result), directory, evidence_name="church.snap",
                         evidence=b"{}")
    (directory / "watch.json").write_text('{"version": 2, "watch_conditions": []}')
    house = tmp_path / "house.md"
    house.write_text(f"# House\n\n- {CONVENTIONS_LINE}\n")
    return directory, house


def test_a_lan_client_reads_no_plan_no_files_and_no_paths(church_show, tmp_path):
    import json as json_module

    directory, house = church_show
    plan = json_module.loads((directory / "plan.json").read_text())
    app = create_app(initial_bundle=str(directory), initial_conventions=str(house),
                     initial_plan=plan, initial_plan_path=str(directory / "plan.json"),
                     initial_watch_conditions_path=str(directory / "watch.json"))
    with fastapi_testclient.TestClient(app, **LAN) as phone:
        page = phone.get("/").text
        status = phone.get("/api/status").text
        conditions = phone.get("/api/watch-conditions")
    assert conditions.status_code == 200
    startup = _startup(page)
    assert set(startup) <= {"instance", "remote", "console", "bundle", "finding_codes",
                            "severities", "build_detail_codes", "detail_note_sources",
                            "console_models"}
    assert startup["bundle"] == {"name": "church", "directory": "church", "demo": False}
    for text in (page, status, conditions.text):
        assert "Pastor" not in text            # a channel of the plan
        assert CONVENTIONS_LINE not in text     # the conventions
        assert "Choir Cond" not in text
        assert str(tmp_path) not in text        # an absolute path on the laptop
    assert conditions.json()["path"] == "watch.json"
    assert json_module.loads(status)["bundle"] == "church"

    with fastapi_testclient.TestClient(app) as laptop:
        full = _startup(laptop.get("/").text)
        assert full["plan"] and full["build"] and str(tmp_path) in laptop.get("/").text
        assert laptop.get("/api/status").json()["bundle"] == str(directory)
