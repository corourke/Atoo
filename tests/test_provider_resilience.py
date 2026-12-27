"""The model-provider layer under a host that misbehaves.

Every case runs against a real HTTP server on 127.0.0.1 that plays a script:
an answer with a status, a stream cut mid-chunk, a connection dropped before
any reply, a stream that ends without its end event. Each provider -- Claude,
the OpenAI-compatible `api`, and Ollama -- is pointed at it with
`base_url`. No real provider is reached.

- A transient answer before the reply begins (a 429 that gives a
  Retry-After, 5xx, 529, a dropped connection) is asked once more, after the host's Retry-After held to
  5-20 s, and said at INFO; never a second time, never for another 4xx, and
  never once the reply has begun.
- ATOO_AI_TIMEOUT is read the same way for all three, and refused when it is
  not a number of seconds more than 0.
- An SSE comment line before the first event does not make a stream read as
  one JSON body.
- A stream cut mid-chunk is an AIProviderError keeping what arrived.
- A stream that ends without its end event is a truncated reply, not an
  answer.
- Only a 400 about the reply schema itself is asked again without it.
"""

from __future__ import annotations

import json
import socket
import threading

import pytest

from atoo import ai_provider
from atoo.ai_provider import (AIProviderError, ApiKeyProvider, ClaudeProvider, OllamaProvider,
                              _schema_refused, provider_from_env)


# --- a scripted host --------------------------------------------------------

def _reply(status: int, body: bytes = b"", headers: dict | None = None) -> bytes:
    head = [f"HTTP/1.1 {status} X", f"Content-Length: {len(body)}", "Connection: close"]
    head += [f"{k}: {v}" for k, v in (headers or {}).items()]
    return ("\r\n".join(head) + "\r\n\r\n").encode() + body


def _chunked(*pieces: bytes, cut: bool = False) -> bytes:
    """A 200 sending `pieces` as chunks; `cut` promises a last chunk longer
    than what is sent, then closes -- a stream cut mid-chunk."""
    out = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
    for piece in pieces:
        out += f"{len(piece):x}\r\n".encode() + piece + b"\r\n"
    if cut:
        return out + b"400\r\n" + b"partial"
    return out + b"0\r\n\r\n"


DROP = object()   # close the connection with no reply at all


class Host:
    """Answers each request with the next item of `script`: raw bytes, or
    DROP. Records each request's body."""

    def __init__(self, *script):
        self.script = list(script)
        self.requests: list[dict] = []
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.url = f"http://127.0.0.1:{self.sock.getsockname()[1]}"
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self) -> None:
        while self.script:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            with conn:
                data = b""
                while b"\r\n\r\n" not in data:
                    data += conn.recv(65536)
                head, body = data.split(b"\r\n\r\n", 1)
                length = next((int(line.split(b":")[1]) for line in head.split(b"\r\n")
                               if line.lower().startswith(b"content-length:")), 0)
                while len(body) < length:
                    body += conn.recv(65536)
                self.requests.append(json.loads(body or b"{}"))
                step = self.script.pop(0)
                if step is DROP:
                    conn.shutdown(socket.SHUT_RDWR)
                    continue
                conn.sendall(step)

    def close(self) -> None:
        self.sock.close()


@pytest.fixture
def host():
    made: list[Host] = []

    def make(*script) -> Host:
        made.append(Host(*script))
        return made[-1]

    yield make
    for h in made:
        h.close()


@pytest.fixture
def waits(monkeypatch):
    seen: list[float] = []
    monkeypatch.setattr(ai_provider, "_retry_sleep", seen.append)
    return seen


def _claude_events(text: str, *, end: bool = True) -> list[bytes]:
    events = [{"type": "message_start", "message": {"id": "m", "usage": {"input_tokens": 5}}},
              {"type": "content_block_delta", "index": 0,
               "delta": {"type": "text_delta", "text": text}},
              {"type": "message_delta", "delta": {"stop_reason": "end_turn"},
               "usage": {"output_tokens": 3}}]
    if end:
        events.append({"type": "message_stop"})
    return [f"data: {json.dumps(e)}\n\n".encode() for e in events]


def _api_events(*texts: str) -> list[bytes]:
    out = [f"data: {json.dumps({'choices': [{'delta': {'content': t}}]})}\n\n".encode()
           for t in texts]
    return out + [b"data: [DONE]\n\n"]


def _ollama_events(*texts: str, end: bool = True) -> list[bytes]:
    out = [json.dumps({"message": {"content": t}, "done": False}).encode() + b"\n" for t in texts]
    if end:
        out.append(json.dumps({"message": {"content": ""}, "done": True}).encode() + b"\n")
    return out


def _claude(h: Host) -> ClaudeProvider:
    return ClaudeProvider(api_key="k" * 12, base_url=h.url, show_progress=True, timeout=10)


def _api(h: Host) -> ApiKeyProvider:
    return ApiKeyProvider(api_key="k" * 12, model="m", base_url=h.url, show_progress=True,
                          timeout=10)


def _ollama(h: Host) -> OllamaProvider:
    provider = OllamaProvider(model="m", base_url=h.url, timeout=10, num_ctx=8192)
    provider.show_progress = True
    provider._model_context_ceiling = lambda: None
    return provider


def _ask(provider) -> str:
    return provider.complete(system="s", user="u")


# --- one retry before the reply begins ---------------------------------------

def test_an_overloaded_claude_is_asked_once_more_after_its_retry_after(host, waits, capsys):
    h = host(_reply(529, b'{"error": "overloaded"}', {"Retry-After": "2"}),
             _chunked(*_claude_events("hello")))
    assert _ask(_claude(h)) == "hello"
    assert len(h.requests) == 2
    assert waits == [5.0]   # 2 s asked for, held to the 5 s floor
    err = capsys.readouterr().err
    assert "answered HTTP 529 before the reply began; asking once more in 5 s" in err


def test_a_429_with_no_retry_after_is_a_cap_and_one_call(host, waits):
    h = host(_reply(429, b"spend limit reached"))
    with pytest.raises(AIProviderError, match="HTTP 429"):
        _ask(_api(h))
    assert len(h.requests) == 1 and waits == []


def test_a_long_retry_after_is_held_to_twenty_seconds(host, waits):
    h = host(_reply(429, b"slow down", {"Retry-After": "120"}), _chunked(*_api_events("ok")))
    assert _ask(_api(h)) == "ok"
    assert waits == [20.0]


def test_a_dropped_connection_before_the_reply_is_asked_once_more(host, waits, capsys):
    h = host(DROP, _chunked(*_ollama_events("fine")))
    assert _ask(_ollama(h)) == "fine"
    assert len(h.requests) == 2 and waits == [ai_provider.RETRY_DELAY]
    assert "dropped the connection" in capsys.readouterr().err


@pytest.mark.parametrize("make", [_claude, _api, _ollama], ids=["claude", "api", "ollama"])
def test_a_second_failure_is_the_answer(host, waits, make):
    h = host(_reply(503, b"down"), _reply(503, b"still down"))
    with pytest.raises(AIProviderError, match="HTTP 503"):
        _ask(make(h))
    assert len(h.requests) == 2 and len(waits) == 1


@pytest.mark.parametrize("status", [400, 401, 404, 413])
def test_a_request_the_host_calls_wrong_is_not_asked_again(host, waits, status):
    h = host(_reply(status, b"no"))
    with pytest.raises(AIProviderError, match=f"HTTP {status}"):
        _ask(_claude(h))
    assert len(h.requests) == 1 and waits == []


def test_a_stream_cut_after_it_began_is_never_asked_again(host, waits):
    h = host(_chunked(*_claude_events("half a pl")[:2], cut=True), _chunked(*_claude_events("x")))
    with pytest.raises(AIProviderError) as caught:
        _ask(_claude(h))
    assert len(h.requests) == 1 and waits == []
    assert caught.value.partial_text == "half a pl"


# --- a stream cut mid-chunk keeps what arrived --------------------------------

@pytest.mark.parametrize("make, events", [
    (_claude, _claude_events("abc")[:2]),
    (_api, _api_events("abc")[:1]),
    (_ollama, _ollama_events("abc", end=False)),
], ids=["claude", "api", "ollama"])
def test_a_stream_cut_mid_chunk_is_an_error_with_the_partial_text(host, waits, make, events):
    h = host(_chunked(*events, cut=True))
    with pytest.raises(AIProviderError, match="isn't responding") as caught:
        _ask(make(h))
    assert caught.value.partial_text == "abc"


# --- a stream that ends without its end event --------------------------------

def test_a_claude_stream_with_no_message_stop_is_truncated(host, waits):
    h = host(_chunked(*_claude_events("most of a change", end=False)))
    with pytest.raises(AIProviderError, match="stopped before its end") as caught:
        _ask(_claude(h))
    assert caught.value.partial_text == "most of a change"


def test_an_ollama_stream_with_no_done_is_truncated(host, waits):
    h = host(_chunked(*_ollama_events("most of a ", "change", end=False)))
    with pytest.raises(AIProviderError, match="stopped before its end") as caught:
        _ask(_ollama(h))
    assert caught.value.partial_text == "most of a change"


# --- an SSE comment line ------------------------------------------------------

def test_a_keep_alive_comment_before_the_first_event_is_skipped(host, waits):
    h = host(_chunked(b": OPENROUTER PROCESSING\n\n", b": OPENROUTER PROCESSING\n\n",
                      *_api_events("one ", "reply")))
    assert _ask(_api(h)) == "one reply"


def test_a_stream_that_opens_with_an_event_line_is_a_stream(host, waits):
    h = host(_chunked(b"event: message\n", *_api_events("streamed")))
    assert _ask(_api(h)) == "streamed"


# --- ATOO_AI_TIMEOUT, the same for every provider -----------------------------

PROVIDERS = {"claude": {"ANTHROPIC_API_KEY": "k"},
             "api": {"ATOO_AI_PROVIDER": "api", "ATOO_AI_API_KEY": "k"},
             "ollama": {"ATOO_AI_PROVIDER": "ollama"}}


@pytest.mark.parametrize("name", PROVIDERS)
def test_every_provider_honors_the_timeout(name):
    assert provider_from_env({**PROVIDERS[name], "ATOO_AI_TIMEOUT": "45"}).timeout == 45.0


@pytest.mark.parametrize("name, default", [("claude", 600.0), ("api", 600.0), ("ollama", 120.0)])
def test_unset_is_each_providers_default(name, default):
    assert provider_from_env(PROVIDERS[name]).timeout == default


@pytest.mark.parametrize("name", PROVIDERS)
@pytest.mark.parametrize("bad", ["0", "-5", "soon", "nan", "inf"])
def test_a_timeout_that_is_not_seconds_more_than_0_is_refused(name, bad):
    with pytest.raises(AIProviderError, match="ATOO_AI_TIMEOUT must be a number of seconds"):
        provider_from_env({**PROVIDERS[name], "ATOO_AI_TIMEOUT": bad})


# --- a 400 about the schema, and only the schema ------------------------------

@pytest.mark.parametrize("message, refused", [
    ("HTTP 400 output_config.format.schema: too many properties", True),
    ("HTTP 400 output_config.format: unsupported keyword", True),
    ("HTTP 400 output_config.effort: Input should be 'low', 'medium' or 'high'", False),
    ("HTTP 400 output_config: effort is not supported on this model", False),
    ("HTTP 400 json_schema too complex", True),
])
def test_only_a_400_about_the_schema_is_a_schema_refusal(message, refused):
    assert _schema_refused(message) is refused
