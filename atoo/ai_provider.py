"""The AI provider abstraction -- FR-X.9: "swappable behind one interface
with no vendor SDK in the compiler core... a base-URL swap, not a second
code path." Every provider here talks plain HTTP via urllib (stdlib), the
same approach an early spike already validated against a
real Ollama endpoint -- no new dependency, and nothing in atoo.rules
or atoo.generate imports a vendor SDK or knows which provider it's
talking to.

Two real backends ship (a user-supplied API key by default, a local
Ollama endpoint for the offline option -- FR-X.9's "at minimum"), plus a
FakeProvider so every test in this project can run without a network or a
live model. Do not add a test that calls ApiKeyProvider or OllamaProvider
against a real endpoint -- there is no API key and no Ollama server in
this environment (or CI), and there doesn't need to be one: the contract
under test is "does the caller correctly turn a provider's text response
into a RulesIR", not "does a specific model produce a good response",
which is what the early spike and the model sweep it fed
were for.
"""

from __future__ import annotations

import contextlib
import http.client
import json
import math
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import ClassVar, Mapping, Protocol

from atoo import schema_check, strict_schema
from atoo.progress import (BuildStopped, ModelCallProgress, StopSignal, input_total,
                                _shutdown_socket, current_stop_signal)


_CLAUDE_EFFORTS = ("low", "medium", "high", "xhigh", "max")

# Per-role effort (2026-09-27). The generator is the one call that has to
# hold a whole show in mind; the critic writes a few hundred tokens of
# findings and the watchlist drafts a handful of conditions. A real
# festival build on Sonnet 5 at one effort for all three spent $0.37 of the
# critic's $0.46 thinking, to return ~450 tokens. So each role takes its
# own setting, keyed by the `label` every call already passes; any other
# label (a patch's "change", say) runs at the generator's effort.
# `medium` is the default for the critic and the watchlist.
#
# `resolve` (2026-09-30, `conventions_resolve.py`): the one call that
# rewrites the house conventions and the domain knowledge as resolved
# rules, made only when either changes. Sonnet at
# `high` by default, whatever the generator runs on -- it runs rarely,
# every build of every show reads what it wrote, and a misreading there
# repeats in each of them, so it is the best-spent thinking in the
# pipeline (and a Haiku generator must not mean a Haiku reading).
ROLE_EFFORT_ENV = {
    "generator": "ATOO_AI_EFFORT",
    "critic": "ATOO_AI_CRITIC_EFFORT",
    "watchlist": "ATOO_AI_WATCHLIST_EFFORT",
    "resolve": "ATOO_AI_RESOLVE_EFFORT",
}
# Every stage defaults to Sonnet 5.5 at medium effort: one
# setting for every role; each still has its own variable.
ROLE_EFFORT_DEFAULTS = {"generator": "medium", "critic": "medium", "watchlist": "medium",
                        "resolve": "medium"}

# Per-role MODEL (2026-09-28, cost-reduction slice A). The generator
# constructs a whole show; the critic reads one and
# writes a few hundred tokens of findings that gate nothing; the
# watchlist selects a handful of conditions that are validated before
# they touch disk. On the one measured festival build the critic's single
# finding restated the generator's own note, for a quarter of the bill.
# Until 2026-10-01 the two reading roles ran on Haiku by default. After the
# Haiku rebuilds showed it had too many problems and did not save money,
# every role now runs
# on the current Sonnet (`DEFAULT_MODEL`) unless told otherwise, announced
# at INFO as before. The generator, and any label not named here (a
# patch's "change"), run on `model` (ATOO_AI_MODEL), whose default is
# the same model.
#
# `resolve` stays on that model whatever the generator runs on (see
# ROLE_EFFORT_DEFAULTS above).
ROLE_MODEL_ENV = {
    "critic": "ATOO_AI_CRITIC_MODEL",
    "watchlist": "ATOO_AI_WATCHLIST_MODEL",
    "resolve": "ATOO_AI_RESOLVE_MODEL",
}
# Sonnet 5.5 is the default: same price as Sonnet 5 ($2 / $10 per MTok).
DEFAULT_MODEL = "claude-sonnet-5-5"
ROLE_MODEL_DEFAULTS = {"critic": DEFAULT_MODEL, "watchlist": DEFAULT_MODEL,
                       "resolve": DEFAULT_MODEL}
# The roles that READ rather than construct: never sent a thinking budget
# (`thinking_budget_for`), whatever model they run on.
READING_ROLES = ("critic", "watchlist")

# Extended thinking on the models that take a BUDGET rather than adaptive
# thinking (Haiku 4.5 and the 4.5-and-older family). Those models think
# only when asked, and until 2026-09-28 the provider never asked: Haiku
# laid out whole shows cold while Sonnet 5 spent ~40K tokens of reasoning
# on the same task. The budget is sent for the generator (and any other
# constructing call), never for the critic or the watchlist, which select
# rather than construct. `budget_tokens` must be at least 1024 and below
# `max_tokens`; 0 turns it off. Said at INFO on the first call.
THINKING_BUDGET_ENV = "ATOO_AI_THINKING_BUDGET"
DEFAULT_THINKING_BUDGET = 16000
MIN_THINKING_BUDGET = 1024
_THINKING_BUDGET_MODELS = ("claude-haiku-4-5", "claude-sonnet-4-5", "claude-opus-4-5",
                           "claude-opus-4-1")


def thinking_budget_supported(model: str) -> bool:
    """True for a model whose thinking is switched on with `budget_tokens`
    (and is otherwise off); False for the adaptive-thinking models and
    for anything unknown, where sending a budget would be a 400."""
    return model.startswith(_THINKING_BUDGET_MODELS)

# Which models take which effort levels (the claude-api reference,
# 2026-09-27). Checked by prefix, and only the exceptions are listed: an
# unlisted model -- every current one -- takes all five.
#   - Haiku 4.5 and Sonnet 4.5 refuse `effort` outright (a 400), so none
#     is sent there, for any role, and that is said once at INFO.
#   - Opus 4.5 takes low/medium/high; Opus 4.6 and Sonnet 4.6 everything
#     but xhigh. A level outside that is a setting the API cannot take,
#     so it is refused before a call is spent, not guessed down.
_NO_EFFORT_MODELS = ("claude-haiku-4-5", "claude-sonnet-4-5")
_EFFORT_LEVELS_BY_MODEL = (
    ("claude-opus-4-5", ("low", "medium", "high")),
    ("claude-opus-4-6", ("low", "medium", "high", "max")),
    ("claude-sonnet-4-6", ("low", "medium", "high", "max")),
)


# Models that are never sent a reply schema (`output_config.format`),
# haiku among them. The
# reply is validated locally against the full plan format either way; what
# a schema would add is the guarantee of well-formedness, and on Haiku that
# is not worth the compile and the risk of a refused schema.
_NO_REPLY_SCHEMA_MODELS = ("claude-haiku-",)


def reply_schema_sent(model: str) -> bool:
    """False for a model that is never sent `output_config.format`."""
    return not model.startswith(_NO_REPLY_SCHEMA_MODELS)


def effort_supported(model: str) -> bool:
    """False for a model that refuses `output_config.effort` entirely."""
    return not model.startswith(_NO_EFFORT_MODELS)


def effort_levels(model: str) -> tuple[str, ...]:
    """The effort levels `model` accepts; () when it takes none."""
    if not effort_supported(model):
        return ()
    for prefix, levels in _EFFORT_LEVELS_BY_MODEL:
        if model.startswith(prefix):
            return levels
    return _CLAUDE_EFFORTS

# Chars per token, for sizing a context window without a tokenizer.
# Measured: the Ollama server logged task.n_tokens = 4739 for the
# 17,595-character touringband generator prompt -> 3.71. Set lower than
# the measurement on purpose, so estimates run high; under-sizing a
# context window truncates silently, over-sizing only costs memory.
CHARS_PER_TOKEN = 3.4


class AIProviderError(RuntimeError):
    """Raised for a provider call that could not produce a text response
    at all -- a network failure, a non-2xx response, a response shape
    this module doesn't recognize. Never raised for "the model's answer
    wasn't useful JSON" -- that's extract.py's ExtractionError, a
    different failure at a different layer (the provider's job is only to
    return text).

    `partial_text` carries whatever arrived before the failure, when the
    provider streams. A local model can spend an hour generating and then
    time out; without the partial there is no way to tell whether it was
    producing a sensible plan slowly or repeating itself forever, and
    those call for opposite responses."""

    def __init__(self, *args, partial_text: str = ""):
        super().__init__(*args)
        self.partial_text = partial_text


#: What a failed or refused provider call says first, in ONE place so it can
#: be reworded by editing this string. The provider's own reason follows on
#: its own line (`not_responding`). Nothing here is specific to a spend limit
#: or to any one failure: a spend limit is a provider error with a reason.
AI_NOT_RESPONDING = "The AI isn't responding."


def redact(text: str, *secrets: str) -> str:
    """`text` with every key in `secrets` blanked: a host may echo the key
    it was sent back in an error body, and that body is printed and kept in
    the build log."""
    for secret in secrets:
        if secret and len(secret) >= 8:
            text = text.replace(secret, "[key hidden]")
    return text


def not_responding(reason: str, *secrets: str) -> str:
    """`AI_NOT_RESPONDING`, then `reason` -- the provider's own words, the
    status, the connection error -- on its own line. A key the provider
    echoed back is blanked: it is never shown."""
    return f"{AI_NOT_RESPONDING}\n  Reason: {redact(reason, *secrets).strip()}"


# ---------------------------------------------------------------------------
# Stop: ending a model call from another thread
# ---------------------------------------------------------------------------
#
# The Setup UI's Stop (`progress.StopSignal`) has to end the call itself --
# not set a flag the stream loop reads when the next line arrives, because
# the longest stretch of a hosted build is the one where no line arrives
# (thinking, display omitted), and a local model can sit silent before its
# first byte for minutes. Only closing the connection stops the spend: a
# request abandoned in a background thread runs on, and bills, to the end.
#
# So a call made under a stop signal opens its connection through a
# handler that remembers it, and registers a closer that shuts that
# socket. `StopSignal.stop()` runs the closer in the stopping thread; the
# read blocked in the provider's thread wakes with an EOF or an error, and
# `_open` turns whatever that was into `BuildStopped`. It is the same for
# every provider here, because every one of them is urllib: the OpenAI-
# compatible API, Anthropic's, and Ollama's.
#
# A call made with no stop signal (every CLI run, every test that patches
# `urllib.request.urlopen`) goes through `urlopen` exactly as before; in a
# terminal, Ctrl-C interrupts the read on its own.


def _tracked(http_class, stop: StopSignal, conns: list):
    """`http_class`, remembered in `conns`, refusing to connect once
    stopped -- and closing at once if the stop landed during the connect,
    when there was not yet a socket to shut."""

    class _Tracked(http_class):
        def connect(self):
            stop.check()
            super().connect()
            if stop.stopped:
                self.close()
                stop.check()

    def factory(*args, **kwargs):
        conn = _Tracked(*args, **kwargs)
        conns.append(conn)
        return conn

    return factory


class _StopHTTPHandler(urllib.request.HTTPHandler):
    def __init__(self, stop: StopSignal, conns: list) -> None:
        super().__init__()
        self._stop, self._conns = stop, conns

    def do_open(self, http_class, req, **kwargs):
        return super().do_open(_tracked(http_class, self._stop, self._conns), req, **kwargs)


class _StopHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, stop: StopSignal, conns: list) -> None:
        super().__init__()
        self._stop, self._conns = stop, conns

    def do_open(self, http_class, req, **kwargs):
        return super().do_open(_tracked(http_class, self._stop, self._conns), req, **kwargs)


#: The answers worth asking once more for, before a reply has begun: a host that is down or overloaded (Anthropic's 529), and too many
#: requests -- a 429 only when it says when to come back (Retry-After). A 429
#: without one is a spend cap or a used-up quota, which waiting does not
#: clear. Never any other 4xx: those say the request itself is wrong.
_TRANSIENT_STATUS = frozenset({429, 500, 502, 503, 504, 529})


def _transient(exc: urllib.error.HTTPError) -> bool:
    if exc.code not in _TRANSIENT_STATUS:
        return False
    if exc.code == 429:
        headers = getattr(exc, "headers", None)
        return headers is not None and headers.get("retry-after") is not None
    return True
#: How long to wait before the one retry, in seconds: the host's Retry-After,
#: held between these two, or RETRY_DELAY when it gives none.
RETRY_DELAY_MIN, RETRY_DELAY, RETRY_DELAY_MAX = 5.0, 10.0, 20.0
#: How the wait is slept with no stop signal; a test replaces it.
_retry_sleep = time.sleep


def _retry_delay(exc: BaseException) -> float:
    headers = getattr(exc, "headers", None)
    raw = headers.get("retry-after") if headers is not None else None
    try:
        asked = float(raw) if raw is not None else RETRY_DELAY
    except (TypeError, ValueError):
        asked = RETRY_DELAY
    if not math.isfinite(asked):
        asked = RETRY_DELAY
    return min(max(asked, RETRY_DELAY_MIN), RETRY_DELAY_MAX)


def _dropped(exc: BaseException) -> bool:
    """A connection refused, reset or closed before the reply began -- not a
    timeout (the host may still be working, and paying for it) and not a name
    that did not resolve (no internet: asking again does not help)."""
    reason = getattr(exc, "reason", exc) if isinstance(exc, urllib.error.URLError) else exc
    return isinstance(reason, ConnectionError)


def _first_answer(open_once, req, stop: StopSignal | None, note: bool):
    """`open_once()` -- the response, once its headers are in -- asked once more
    when the host answers a transient status or the connection
    drops before anything of the reply has arrived. Nothing has been streamed
    at that point, so nothing is lost and nothing is paid for twice. Said at
    INFO; a stop during the wait ends it."""
    for attempt in (1, 2):
        try:
            return open_once()
        except urllib.error.HTTPError as exc:
            if attempt == 2 or not _transient(exc):
                raise
            what, delay = f"answered HTTP {exc.code}", _retry_delay(exc)
            exc.close()
        except (urllib.error.URLError, ConnectionError, http.client.HTTPException) as exc:
            if attempt == 2 or not _dropped(exc):
                raise
            what, delay = f"dropped the connection ({getattr(exc, 'reason', exc)})", RETRY_DELAY
        if note:
            host = urllib.parse.urlsplit(req.full_url).netloc
            print(f"NOTE {host} {what} before the reply began; asking once more in "
                  f"{delay:.0f} s", file=sys.stderr, flush=True)
        if stop is not None:
            if stop.wait(delay):
                raise BuildStopped("stopped by you")
        else:
            _retry_sleep(delay)
    raise AssertionError("unreachable")


@contextlib.contextmanager
def _open(req, timeout: float, stop: StopSignal | None, *, note: bool = False):
    """`urllib.request.urlopen(req)`, stoppable when `stop` is set, and asked
    once more when it fails before the reply begins (`_first_answer`; `note`
    says so on stderr).

    Under a stop signal, anything that goes wrong after the stop -- an EOF
    that ends the loop early, an IncompleteRead, a reset, an error event
    parsed from half a line -- is the stop, and raised as `BuildStopped`.
    A stream that simply ENDS after a stop is one too: what arrived is not
    the answer, and must never be returned as though it were."""
    if stop is None:
        opened = _first_answer(lambda: urllib.request.urlopen(req, timeout=timeout),
                               req, None, note)
        with opened as resp:
            yield resp
        return
    conns: list = []
    responses: list = []

    def close_all() -> None:
        # Before the headers: the connection's socket. After them, urllib
        # has let go of that (`do_open` sets `h.sock = None`) and the only
        # handle left is the response's own reader -- so both are shut.
        for conn in list(conns):
            _shutdown_socket(getattr(conn, "sock", None))
        for resp in list(responses):
            _shutdown_socket(_response_socket(resp))

    try:
        stop.check()
        with stop.closing(close_all):
            opener = urllib.request.build_opener(_StopHTTPHandler(stop, conns),
                                                 _StopHTTPSHandler(stop, conns))
            opened = _first_answer(lambda: opener.open(req, timeout=timeout), req, stop, note)
            with opened as resp:
                responses.append(resp)
                # A stop that landed between the headers and the line
                # above found no response to shut: shut it now.
                if stop.stopped:
                    close_all()
                yield resp
            stop.check()
    except BuildStopped:
        raise
    except BaseException:
        if stop.stopped:
            raise BuildStopped("stopped by you") from None
        raise


def _response_socket(resp):
    """The socket under an `http.client.HTTPResponse`: its reader's raw
    `SocketIO`'s socket. None for anything else (a test's fake)."""
    raw = getattr(getattr(resp, "fp", None), "raw", None)
    return getattr(raw, "_sock", None)


def _check(stop: StopSignal | None) -> None:
    if stop is not None and stop.stopped:
        raise BuildStopped("stopped by you")


def _flag(value: str | None, default: bool = True) -> bool:
    """An on/off environment setting: unset is `default`; 0, off, false and
    no (any case) are off; anything else is on."""
    if value is None or not value.strip():
        return default
    return value.strip().lower() not in ("0", "off", "false", "no")


# Claude models on which thinking is ON when the request says nothing
# about it. Asking these for `display: "summarized"` changes what comes
# back, not what the model does or what it costs: thinking is billed the
# same under every display setting. On a model outside this list, sending
# `thinking` would turn thinking on where it was off (a real change in
# cost and behaviour), or be refused outright -- so it is not sent there.
_THINKING_ON_BY_DEFAULT = ("claude-opus-5", "claude-sonnet-5", "claude-fable-5",
                           "claude-mythos-5")


# The output ceiling a Claude build gets unless ATOO_AI_MAX_TOKENS
# says otherwise: each model's own maximum. Haiku 4.5 stops at 64K; the
# current Opus, Sonnet and Fable models take 128K (streaming, which every
# call here is).
_MAX_OUTPUT_64K = ("claude-haiku-",)
DEFAULT_MAX_TOKENS = 128000


def default_max_tokens(model: str) -> int:
    return 64000 if model.startswith(_MAX_OUTPUT_64K) else DEFAULT_MAX_TOKENS


def thinking_summaries_supported(model: str) -> bool:
    return model.startswith(_THINKING_ON_BY_DEFAULT)


class AIProvider(Protocol):
    """One method, on purpose: every call site (extraction, and FR-X.8(c)'s
    O6 narration, per FR-X.9's "callable from the watch loop, not just
    from FR-1's compiler") needs exactly a system prompt in, text out.

    `label` names the call's ROLE for whoever is watching progress or
    usage output ("generator", "critic", ...) -- it is not part of the
    request sent to the model. Two calls against the same model print
    identical progress/usage lines without it, which is exactly what a
    real generate+critic run does: nothing distinguishes
    them. Optional and purely cosmetic -- but every provider here passes
    it to its `progress.ModelCallProgress`, whose listener snapshots carry
    it as `label`: it is the phase the Setup UI's build readout names."""

    def complete(self, *, system: str, user: str,
                 response_schema: dict | None = None, label: str = "") -> str: ...


PRICE_IN_ENV = "ATOO_AI_PRICE_IN"
PRICE_OUT_ENV = "ATOO_AI_PRICE_OUT"
PRICE_CACHED_ENV = "ATOO_AI_PRICE_CACHED"
#: xAI reports what a call cost in ticks of 1e-10 USD (`usage.cost_in_usd_ticks`;
#: assumed from xAI's documentation, not confirmed against a live response here).
USD_PER_TICK = 1e-10
#: The api provider's read timeout: a reasoning model can think for minutes
#: before its first token. ATOO_AI_TIMEOUT overrides it.
API_TIMEOUT = 600.0
#: The Claude provider's: a full plan at high effort is not a fast call.
CLAUDE_TIMEOUT = 600.0
#: Ollama's: a local model answers its first token sooner, or not at all.
OLLAMA_TIMEOUT = 120.0


def _timeout(env: Mapping[str, str], default: float) -> float:
    """ATOO_AI_TIMEOUT, read the same way for every provider:
    seconds of silence before a call is given up on, more than 0. Unset is
    `default`. Zero would make the socket non-blocking, which fails at once."""
    raw = (env.get("ATOO_AI_TIMEOUT") or "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        value = math.nan
    if not (math.isfinite(value) and value > 0):
        raise AIProviderError(f"ATOO_AI_TIMEOUT must be a number of seconds more than 0, "
                              f"got {raw!r}")
    return value
#: Lets xAI cache the prompt prefix across calls; a host that does not know
#: it ignores it. Its value is stable per show (`conv_id_for`), so `build`
#: and `patch` on one show share the cache.
CONV_ID_HEADER = "x-grok-conv-id"


def conv_id_for(show_dir: "str | os.PathLike | None" = None) -> str:
    """The `x-grok-conv-id` for a show: the same for every command on the same
    show folder, different for another, so a host that caches the prompt
    prefix (xAI) can reuse it across `build` and `patch`.

    A one-way hash, truncated, of the show folder's resolved path, so it
    carries neither the path nor anything in the show (no channel names) and
    never the API key. With no show, the same hash of the working folder: a
    stable fallback, not a random one."""
    import hashlib

    where = os.path.realpath(os.fspath(show_dir) if show_dir is not None else os.getcwd())
    kind = "show" if show_dir is not None else "folder"
    return hashlib.sha256(f"atoo-conv:{kind}:{where}".encode()).hexdigest()[:32]


class Prompt(str):
    """A user message that knows where its cacheable parts end.

    It IS the message: as a `str` it is the plain concatenation of its
    groups and its tail, so every provider that sends one string sends
    exactly the text it always did. Only the Claude provider reads the
    structure, to put `cache_control` breakpoints after each group.

    `groups` run from the part that changes least to the part that changes
    most, and each ends with the separator that follows it, so the pieces
    join to the same bytes the old single f-string produced:

    * the TRUE-STATIC group first: the same on every command and every show
      (the domain knowledge), or empty where the call sends none. Behind
      the system prompt, which is static too, it is the widest prefix any
      two calls of this role share;
    * the SHOW-STABLE group: the conventions, the same for every command in
      a show until the engineer edits them;
    * the CALL-STABLE group: what one command re-sends on a repair or a
      fix-up round (the desk as it stands, the input list, the plan).

    `tail` is what is different on every call (the request, the reply that
    was refused). Nothing in a group may carry a timestamp, a counter or an
    unordered collection: a byte that moves before a breakpoint is a cache
    miss on everything after it.
    """

    groups: tuple[str, ...]
    tail: str
    #: An assistant turn to put between the groups and the tail, or None. A provider that sends
    #: chat messages may then send the groups as one user turn, this as an assistant turn and the
    #: tail as a second user turn (`chat_messages`): the second turn's start is a point a local
    #: host can checkpoint its prompt cache at, and it is the same in every call that shares the
    #: groups. llama.cpp keeps a model with sliding-window attention (gemma3) reusable only from
    #: such checkpoints -- at the start of a user turn, and near a prompt's end -- so a prefix
    #: shared inside ONE user turn is read again on every call (`atoo build --intent-steps`).
    #: The string itself (what the other providers send) is unchanged.
    turn: str | None

    def __new__(cls, groups, tail: str = "", turn: str | None = None):
        groups = tuple(groups)
        if len(groups) > MAX_USER_BREAKPOINTS:
            raise ValueError(f"at most {MAX_USER_BREAKPOINTS} cached groups in a prompt, "
                             f"got {len(groups)}")
        self = super().__new__(cls, "".join(groups) + tail)
        self.groups = groups
        self.tail = tail
        self.turn = turn
        return self

    def with_tail(self, more: str) -> "Prompt":
        """The same cached groups with `more` after the tail: a repair call
        re-sends the original prompt and adds what was wrong with the
        reply, and must read the original from cache."""
        return Prompt(self.groups, self.tail + more, self.turn)


def chat_messages(system: str, user) -> list[dict]:
    """The chat messages for `system` and `user`: one user message, or, for a `Prompt` that
    carries a `turn` and a tail, its groups, the assistant turn and its tail as three messages."""
    turn = getattr(user, "turn", None)
    if turn and getattr(user, "tail", ""):
        return [{"role": "system", "content": system},
                {"role": "user", "content": "".join(user.groups)},
                {"role": "assistant", "content": turn},
                {"role": "user", "content": user.tail}]
    return [{"role": "system", "content": system}, {"role": "user", "content": str(user)}]


#: Prompt caching, from Anthropic's documentation, read 2026-10-22:
#: platform.claude.com, "Prompt caching" (Build with Claude)
#: * a cache entry is written at each `cache_control` breakpoint, up to FOUR
#:   in a request; the prefix is built in the order tools, system, messages;
#: * the default lifetime is 5 minutes, refreshed by each hit; a 1-hour
#:   lifetime costs 2x to write. Atoo uses the 5-minute one (no
#:   measurement says a pause of 5 to 60 minutes between calls is the usual
#:   case; `cache_control` without `ttl` is it);
#: * a write costs 1.25x the input price (5-minute), a read a MODEL-SPECIFIC
#:   fraction of it: 0.1x, but 0.05x on Sonnet 5.5 and Opus 5.5 (the page's
#:   price table: Sonnet 5.5 $2 input, $0.10 read);
#: * `usage.input_tokens` counts only what is AFTER the last breakpoint;
#:   the total input is it plus `cache_creation_input_tokens` plus
#:   `cache_read_input_tokens`;
#: * a prefix below the model's minimum is silently not cached, no error;
#: * a changed thinking or effort setting, or a changed tool or output
#:   format, misses; each role keeps its own constant, so a role's repeats hit.
CACHE_WRITE_MULTIPLIER = 1.25
#: (cache read as a multiple of the input price, minimum cacheable prefix in
#: tokens), per model. Not listed = the 0.1x read of the page's default and
#: no minimum known, so no "below the minimum" claim is made for it.
CACHE_TERMS = {
    "claude-opus-5": (0.1, 512),
    "claude-opus-5-5": (0.05, 512),
    "claude-sonnet-5": (0.1, 1024),
    "claude-sonnet-5-5": (0.05, 512),
    "claude-haiku-4-5": (0.1, 4096),
}
#: Anthropic allows four breakpoints; the system prompt's takes one when the
#: prompt has no true-static group to carry it, so the user message may
#: have three groups.
MAX_USER_BREAKPOINTS = 3
_CACHE = {"type": "ephemeral"}


def claude_cost(model: str, usage: dict, prices: dict) -> float | None:
    """What Anthropic bills for one call, in dollars, or None for a model
    with no listed price: uncached input at the input price, cache writes at
    1.25x (2x for any the API says went to the 1-hour cache), cache reads at
    the model's read multiple, output at the output price."""
    price = prices.get(_undated(model))
    if price is None:
        return None
    read_x = CACHE_TERMS.get(_undated(model), (0.1, 0))[0]
    written = usage.get("cache_creation_input_tokens") or 0
    hour = min(written, ((usage.get("cache_creation") or {}).get("ephemeral_1h_input_tokens")) or 0)
    return ((usage.get("input_tokens") or 0) * price[0]
            + (written - hour) * price[0] * CACHE_WRITE_MULTIPLIER
            + hour * price[0] * 2.0
            + (usage.get("cache_read_input_tokens") or 0) * price[0] * read_x
            + (usage.get("output_tokens") or 0) * price[1]) / 1e6


def _usage_line(who: str, usage: dict, text_chars: int,
                price: tuple[float, float] | None, *, unpriced: str = "",
                cost: tuple[float, str] | None = None, cache_note: str = "") -> str:
    """The one-line spend report every provider that prints one shares:
    `who: N in, M out (~K of it thinking, not returned) -- $x.xx`.
    `price` is (dollars per million input tokens, per million output); with
    none, `unpriced` is appended instead (an empty string appends nothing),
    so a missing price is said, never filled in. `cost` is a (dollars,
    source) the caller worked out itself (`ApiKeyProvider._cost`,
    `ClaudeProvider._cost`); it replaces `price` and the source is said
    after the figure.

    `N` is every input token. Where the call wrote to or read from the
    prompt cache (Claude), the split follows it --
    `N in (U uncached, W cache write, R cache read)` -- and `cache_note` is
    what the caller has to say about a cache that did nothing."""
    sent = input_total(usage)
    got = usage.get("output_tokens") or 0
    line = f"  {who}: {sent:,} in"
    written = usage.get("cache_creation_input_tokens") or 0
    read = usage.get("cache_read_input_tokens") or 0
    if written or read:
        line += (f" ({(usage.get('input_tokens') or 0):,} uncached, "
                 f"{written:,} cache write, {read:,} cache read)")
    elif cache_note:
        line += f" ({cache_note})"
    line += f", {got:,} out"
    # A character count is not a token count, but the ratio is stable
    # enough (CHARS_PER_TOKEN) to say whether the answer or the
    # reasoning ate the budget, which is the decision this informs.
    hidden = got - int(text_chars / CHARS_PER_TOKEN)
    if got and hidden > got * 0.25:
        line += f" (~{hidden:,} of it thinking, not returned)"
    if usage.get("prompt_eval_ms") is not None:
        # Ollama: how long the prompt took to read (a cached prefix is read in a fraction of it).
        line += f", prompt read in {usage['prompt_eval_ms'] / 1000:.1f} s"
    if cost:
        line += f" -- ${cost[0]:.2f}" + (f" ({cost[1]})" if cost[1] else "")
    elif price:
        line += f" -- ${sent / 1e6 * price[0] + got / 1e6 * price[1]:.2f}"
    elif unpriced:
        line += f" -- {unpriced}"
    return line


@dataclass
class ApiKeyProvider:
    """The default: a user-supplied API key against an OpenAI-compatible
    /v1/chat/completions endpoint (matches spike_ai_conventions.py's
    call_openai_compatible, the one already validated). `base_url`
    defaults to OpenAI itself but is deliberately just a string -- any
    OpenAI-compatible host works, which is the whole point of "a base-URL
    swap, not a second code path."

    **It streams** (2026-09-26, for the Setup UI's live view and Stop):
    `stream: true`, read as Server-Sent Events, each delta's text fed to
    the progress readout as it arrives. `stream_options.include_usage`
    asks for the token counts in the last event; a host that refuses that
    field (a 400 naming it) is asked once more without it. A host that
    ignores `stream` and answers with one JSON body is read as one --
    nothing is lost but the live view. `ATOO_AI_STREAM=0` turns
    streaming off, for a host that does something worse. Reasoning a host
    streams separately (`reasoning_content` or `reasoning` on the delta,
    as vLLM, DeepSeek and OpenRouter do) is counted as thinking, never
    returned as the reply."""
    api_key: str
    model: str
    base_url: str = "https://api.openai.com"
    timeout: float = API_TIMEOUT
    stream: bool = True
    show_progress: bool = True
    # Dollars per million tokens, from ATOO_AI_PRICE_IN / ATOO_AI_PRICE_OUT.
    # Both or neither: a host's rates are not in any table here, so unset
    # means the usage line says "no price set" and the build log's cost is
    # None -- never a guess.
    price_in: float | None = None
    price_out: float | None = None
    # Dollars per million CACHED input tokens (ATOO_AI_PRICE_CACHED); unset
    # prices them as ordinary input. Only used with price_in/price_out.
    price_cached: float | None = None
    # Sent as `x-grok-conv-id` so a host that caches the prompt prefix (xAI)
    # can: stable per show (`conv_id_for`, set by `provider_from_env`'s
    # `show_dir`), never derived from the key.
    conv_id: str = field(default_factory=conv_id_for)
    # Send the reply schema as `response_format` (ATOO_AI_STRUCTURED=0 turns
    # it off for a host that does something worse than refuse it).
    structured: bool = True
    # ATOO_AI_REASONING_EFFORT: sent as `reasoning_effort` to a host whose
    # model reasons (xAI, OpenAI); unset sends nothing. ATOO_AI_MAX_TOKENS:
    # `max_completion_tokens`, which bounds hidden reasoning tokens too.
    reasoning_effort: str | None = None
    max_tokens: int | None = None
    #: A reply that fails the change-set format is sent back once with the
    #: validator's message (`patch.compile_change`). The Claude provider
    #: does not: its decoder holds the format and its model rarely needs it.
    repairs_replies: ClassVar[bool] = True
    # This build's own record of each call's thinking-summary notes and
    # usage, keyed by `label`. Populated after every call that names a
    # label; `cli.py` folds it into `plan["meta"]["build_log"]`. Never read back by any
    # provider -- it is the human reviewer's record, not the model's.
    build_log: dict = field(default_factory=dict, init=False, repr=False, compare=False)
    # Optional request fields this host has refused in this run: later calls
    # leave them out at once instead of paying for a refused request.
    refused: set = field(default_factory=set, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if (self.price_in is None) != (self.price_out is None):
            raise AIProviderError(
                f"{PRICE_IN_ENV} and {PRICE_OUT_ENV} go together (dollars per million "
                "input and output tokens): set both, or neither")
        for name, value in ((PRICE_IN_ENV, self.price_in), (PRICE_OUT_ENV, self.price_out),
                            (PRICE_CACHED_ENV, self.price_cached)):
            if value is not None and not value >= 0:
                raise AIProviderError(f"{name} must be a number of dollars, 0 or more, "
                                      f"got {value!r}")

    @property
    def price(self) -> tuple[float, float] | None:
        if self.price_in is None or self.price_out is None:
            return None
        return (self.price_in, self.price_out)

    def _cost(self, usage: dict) -> tuple[float, str] | None:
        """(dollars, a note of where it came from when it is not the plain
        price settings) for one call, or None.
        The host's own cost (`cost_in_usd_ticks`) wins; else the price
        settings, with cached input at ATOO_AI_PRICE_CACHED when set and
        reasoning tokens counted as output when the host keeps them out of
        `completion_tokens` (xAI does: total = prompt + completion +
        reasoning); with neither, None -- never a guess."""
        ticks = usage.get("cost_ticks")
        if isinstance(ticks, (int, float)) and not isinstance(ticks, bool):
            return ticks * USD_PER_TICK, "host-reported cost"
        price = self.price
        if not price or not usage:
            return None
        sent = usage.get("input_tokens", 0)
        out = usage.get("output_tokens", 0)
        notes = []
        reasoning = usage.get("reasoning_tokens") or 0
        total = usage.get("total_tokens")
        if reasoning and (total is None or total - sent - out >= reasoning):
            out += reasoning
            notes.append("reasoning tokens counted as output")
        cached = min(usage.get("cached_tokens") or 0, sent)
        if cached and self.price_cached is not None:
            fresh = (sent - cached) / 1e6 * price[0] + cached / 1e6 * self.price_cached
            notes.append("cached input at the cached price")
        else:
            fresh = sent / 1e6 * price[0]
        return fresh + out / 1e6 * price[1], ", ".join(notes)

    def _report_usage(self, usage: dict, text_chars: int, label: str) -> None:
        if not self.show_progress or not usage:
            return
        who = f"{self.model} ({label})" if label else self.model
        print(_usage_line(who, usage, text_chars, None, unpriced="no price set",
                          cost=self._cost(usage)), file=sys.stderr, flush=True)

    def complete(self, *, system: str, user: str,
                 response_schema: dict | None = None, label: str = "") -> str:
        """One call. The reply schema goes as `response_format` (strict
        `json_schema`) in the wire form `strict_schema` derives from it, and
        the reply is turned back into the shape the caller reads. Every
        optional field of the request (`_OPTIONAL_FIELDS`) is one a host may
        not know: a 400 that names it is asked again without it, once per
        field, and said at INFO. The reply is validated by the caller
        either way."""
        halt = current_stop_signal()
        progress = ModelCallProgress(label, self.model, enabled=self.show_progress,
                                     streams=self.stream, chars_per_token=CHARS_PER_TOKEN)
        wire = (strict_schema.strict_wire(response_schema)
                if response_schema is not None and self.structured
                and "response_format" not in self.refused else None)
        payload = {
            "model": self.model,
            "messages": [{"role": "system", "content": system + (strict_schema.WIRE_NOTE if wire else "")},
                         {"role": "user", "content": user}],
            "temperature": 0,
        }
        if wire is not None:
            payload["response_format"] = {"type": "json_schema", "json_schema": {
                "name": "reply", "strict": True, "schema": wire}}
        if self.reasoning_effort:
            payload["reasoning_effort"] = self.reasoning_effort
        if self.max_tokens:
            payload["max_completion_tokens"] = self.max_tokens
        if self.stream:
            payload["stream"] = True
            payload["stream_options"] = {"include_usage": True}
        for name in self.refused:
            payload.pop(name, None)
        chunks: list[str] = []
        usage: dict = {}
        ok = False
        try:
            while True:
                try:
                    text = self._request(payload, halt, progress, chunks, usage)
                    break
                except urllib.error.HTTPError as exc:
                    # Blanked before either use: the refused-field note below
                    # is printed and kept in the build log, as an error is.
                    detail = redact(exc.read().decode(errors="replace")[:400], self.api_key)
                    field_ = self._refused_field(exc.code, detail, payload)
                    if field_ is None:
                        raise AIProviderError(not_responding(
                            f"{self.base_url} answered HTTP {exc.code} {detail}",
                            self.api_key)) from exc
                    payload.pop(field_)
                    self.refused.add(field_)
                    if field_ == "response_format":
                        payload["messages"][0]["content"] = system
                        wire = None
                    self._info(f"the host at {self.base_url} refused `{field_}` ({detail.strip()[:160]}); "
                               "asked again without it, and not sent again this run"
                               + (" -- the reply is still checked against "
                               "the full plan format here" if field_ == "response_format" else ""))
            ok = True
            if wire is None:
                return text
            return self._unwrap(text, response_schema)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:400]
            raise AIProviderError(not_responding(
                f"{self.base_url} answered HTTP {exc.code} {detail}", self.api_key)) from exc
        except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException,
                KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise AIProviderError(not_responding(
                f"the call to {self.base_url} failed: {exc}", self.api_key),
                partial_text="".join(chunks)) from exc
        finally:
            progress.finish(ok=ok, usage=usage)
            self._report_usage(usage, len("".join(chunks)), label)
            if label:
                priced = self._cost(usage)
                self.build_log[label] = progress.build_log_entry(
                    cost=priced[0] if priced else None)

    def _info(self, message: str) -> None:
        if self.show_progress:
            print(f"NOTE {message}", file=sys.stderr, flush=True)

    @staticmethod
    def _refused_field(code: int, detail: str, payload: dict) -> str | None:
        """The optional request field a 400 is about, if it is one the
        payload still carries; None for any other failure (which is not
        retried: a second call costs money)."""
        if code != 400:
            return None
        low = detail.lower()
        squashed = re.sub(r"[^a-z]", "", low)    # reasoningEffort, reasoning-effort
        for name in _OPTIONAL_FIELDS:
            if name in payload and (name in low or re.sub(r"[^a-z]", "", name) in squashed):
                return name
        if "response_format" in payload and _schema_refused("http 400 " + detail):
            return "response_format"
        return None

    def _unwrap(self, text: str, schema: dict) -> str:
        """The strict-mode reply as the JSON the caller reads (arrays back
        into the maps they stand for), the fields the host said `null` for
        and the schema lets a reply leave out removed -- "not stated" -- and
        said at INFO. Text that is not that JSON is returned as it came; the
        caller's own parsing and validation say what is wrong with it."""
        try:
            reply = json.loads(text)
            dropped: list[str] = []
            plain = strict_schema.from_wire(reply, schema, dropped)
        except (TypeError, ValueError):
            return text
        if dropped:
            names = sorted({re.sub(r"\[\d+\]", "[]", d) for d in dropped})
            self._info(f"{len(dropped)} field(s) came back null and were read as not stated, "
                       f"as if left out: {', '.join(names[:12])}"
                       + (f" and {len(names) - 12} more" if len(names) > 12 else ""))
        return json.dumps(plain)

    def _request(self, payload: dict, halt, progress: ModelCallProgress,
                 chunks: list[str], usage: dict) -> str:
        req = urllib.request.Request(
            f"{self.base_url.rstrip('/')}/v1/chat/completions",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.api_key}",
                     CONV_ID_HEADER: self.conv_id},
        )
        body: list[bytes] = []
        streamed = False
        with _open(req, self.timeout, halt, note=self.show_progress) as resp:
            for raw in resp:
                _check(halt)
                line = raw.decode("utf-8", "replace").strip()
                if not streamed and not body and (not line or line.startswith(":")):
                    # A blank line, or an SSE comment -- the `: keep-alive`
                    # OpenRouter sends while a model thinks:
                    # neither says yet whether this is a stream.
                    continue
                if not streamed and not body and _SSE_FIELD.match(line):
                    streamed = True
                    continue
                if not streamed and (body or not line.startswith("data:")):
                    # Not an event stream: one JSON body (a host that
                    # ignored `stream`, or streaming turned off).
                    body.append(raw)
                    continue
                streamed = True
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    event = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if event.get("error"):
                    err = event["error"]
                    raise AIProviderError(not_responding(
                        f"the stream failed: "
                        f"{err.get('message') if isinstance(err, dict) else err}", self.api_key),
                        partial_text="".join(chunks))
                _read_usage(event.get("usage") or {}, usage)
                for choice in event.get("choices") or []:
                    delta = choice.get("delta") or {}
                    thought = delta.get("reasoning_content") or delta.get("reasoning")
                    if isinstance(thought, str) and thought:
                        progress.add_thinking(len(thought), thought)
                    content = delta.get("content")
                    if isinstance(content, str) and content:
                        chunks.append(content)
                        progress.add_text(len(content), content)
        if streamed:
            return "".join(chunks)
        progress.streams = False
        data = json.loads(b"".join(body))
        text = data["choices"][0]["message"]["content"]
        _read_usage(data.get("usage") or {}, usage)
        if isinstance(text, str):
            progress.add_text(len(text), text)
        return text



#: An SSE field line other than `data:` -- a stream that opens with one is a
#: stream, though no data has come yet.
_SSE_FIELD = re.compile(r"^(event|id|retry):")


def _read_usage(reported: dict, usage: dict) -> None:
    """Fold one `usage` object of a chat completion into `usage`: tokens in
    and out, the total, and what a host adds -- reasoning tokens, cached
    input tokens and (xAI) its own `cost_in_usd_ticks` -- each recorded only
    when the host reports it, never estimated."""
    for ours, theirs in (("input_tokens", "prompt_tokens"), ("output_tokens", "completion_tokens"),
                         ("total_tokens", "total_tokens"), ("cost_ticks", "cost_in_usd_ticks")):
        if isinstance(reported.get(theirs), (int, float)) and not isinstance(reported.get(theirs), bool):
            usage[ours] = reported[theirs]
    for ours, group, theirs in (("reasoning_tokens", "completion_tokens_details", "reasoning_tokens"),
                                ("cached_tokens", "prompt_tokens_details", "cached_tokens")):
        value = (reported.get(group) or {}).get(theirs)
        if isinstance(value, int):
            usage[ours] = value


#: The request fields an OpenAI-compatible host may not know, in the order a
#: 400's text is checked for them. A host that names one is asked again
#: without it (`ApiKeyProvider.complete`); no host is named anywhere.
_OPTIONAL_FIELDS = ("stream_options", "response_format", "reasoning_effort",
                    "max_completion_tokens", "temperature")


# What a 400 about the reply schema ITSELF says (review 2026-09-28, R22).
# The field names are unambiguous; the bare word "schema" is not -- a 400
# about max_tokens can cite "the request schema" -- so it counts only
# beside a word that says the schema could not be compiled or used.
# `output_config` alone is not one: it also holds `effort`, and a 400 about
# `output_config.effort` asked again without the schema fails the same way.
_SCHEMA_FIELDS = ("output_config.format", "format.schema", "output_format", "json_schema",
                  "response_format")
_SCHEMA_TROUBLE = ("too complex", "too large", "too deep", "unsupported", "not supported",
                   "grammar", "compil")


def _schema_refused(message: str) -> bool:
    """True for a 400 that concerns the structured-output schema -- the
    API refusing `output_config.format` itself, not the request's
    content. Anything else, even a 400 whose text happens to contain
    "schema", is not retried: that retry spends a second call."""
    low = message.lower()
    if "http 400" not in low:
        return False
    if any(field in low for field in _SCHEMA_FIELDS):
        return True
    return "grammar" in low or ("schema" in low and any(w in low for w in _SCHEMA_TROUBLE))



def _unreachable_hint(exc: BaseException, base_url: str) -> str:
    """A plain sentence for a name that did not resolve -- the machine has
    no route to the internet, most often because it is on the desk's own
    network (A21, 2026-09-28: `urlopen error [Errno 8] nodename nor
    servname provided` on a Mac cabled to a WING with no uplink). The
    raw error stays in front of it; this only says what it means."""
    reason = getattr(exc, "reason", exc)
    if isinstance(reason, socket.gaierror):
        host = base_url.split("://", 1)[-1].split("/", 1)[0]
        return (f" -- this machine could not look up {host}, so it has no "
                "internet connection right now. On the desk's network, keep a "
                "second connection (Wi-Fi or a phone hotspot) for the internet "
                "and the desk on its own port, then try again.")
    return ""


def _undated(model: str) -> str:
    """`claude-haiku-4-5-20251001` -> `claude-haiku-4-5`: a dated snapshot
    ID prices as its model. A sixpiece build of 2026-09-29 named
    Haiku by its dated ID and its build log recorded no cost at all."""
    return re.sub(r"-\d{8}$", "", model)

@dataclass
class ClaudeProvider:
    """Anthropic's own Messages API.

    Deliberately stdlib urllib rather than the `anthropic` SDK, for the
    reason FR-X.9 gives: "no vendor SDK in the compiler core... a base-URL
    swap, not a second code path." Reaching for the SDK here would make
    this the one provider shaped differently from the other two, which is
    the thing that requirement exists to prevent -- and it would put
    httpx2/pydantic on the dependency list of a tool whose entire pitch is
    that it runs on a laptop at a venue.

    Why a separate class from ApiKeyProvider at all, when that one is
    already "any OpenAI-compatible host": the wire format genuinely
    differs, in ways that are errors rather than cosmetics.

      - `system` is a top-level field, not a message with role "system".
      - auth is `x-api-key`, not `Authorization: Bearer`.
      - `anthropic-version` is required.
      - `max_tokens` is required, not optional.
      - the reply is a *list* of content blocks; the text is whatever the
        `text`-typed ones concatenate to, not `choices[0].message.content`.
      - **no sampling parameters.** `temperature`, `top_p` and `top_k` are
        removed on the current models and return a 400. ApiKeyProvider
        sends `temperature: 0`; sending that here fails the request. Depth
        is controlled by `output_config.effort` instead.

    Thinking is on by default on these models and is left that way: this
    is the one call in the pipeline where the model has to hold a whole
    conventions file and input list in mind at once, which is exactly what
    it helps with.
    """
    api_key: str
    model: str = DEFAULT_MODEL
    base_url: str = "https://api.anthropic.com"
    timeout: float = CLAUDE_TIMEOUT     # ATOO_AI_TIMEOUT
    # Thinking tokens count against this, and thinking is on by default on
    # these models -- so this is a budget for reasoning AND answer, not for
    # the answer. A real touringband run at effort high spent the whole of
    # 32000 and was cut off mid-plan, with the plan itself only ~6k tokens:
    # nearly all of it went to thinking that is never returned. The next
    # ceiling, 64000, failed the same way on the 38-row festival show
    # (2026-09-26): ~46,800 thinking plus ~18,100 of plan against 64,000,
    # short by about 900. So the
    # default is now the model's own output limit (`default_max_tokens`):
    # a ceiling only decides where a run is cut off, and a run cut off
    # bills every token it wrote anyway. Effort, not this, is the cost
    # lever. The usage line after each call is how a runaway shows.
    # Timeouts are not the constraint -- `timeout` is 600s and the call
    # streams. None means "the model's default"; a number is used as given.
    max_tokens: int | None = None
    effort: str = ROLE_EFFORT_DEFAULTS["generator"]   # low ... max -- the generator's
    # Per-role effort, keyed by the call's `label` (ROLE_EFFORT_ENV). A
    # label not in here -- including "generator" -- runs at `effort`.
    role_efforts: dict = field(default_factory=lambda: {
        role: level for role, level in ROLE_EFFORT_DEFAULTS.items() if role != "generator"})
    # Per-role model, keyed the same way (ROLE_MODEL_ENV). A label not in
    # here -- including "generator" -- runs on `model`. Everything that
    # depends on the model (effort, the output ceiling, the price, whether
    # thinking summaries or a thinking budget are asked for) is decided
    # per call from `model_for(label)`, never from `model` alone.
    role_models: dict = field(default_factory=lambda: dict(ROLE_MODEL_DEFAULTS))
    # `budget_tokens` for the constructing calls on a model that takes one
    # (`thinking_budget_supported`). None means DEFAULT_THINKING_BUDGET;
    # 0 means no thinking there. Ignored on the adaptive models.
    thinking_budget: int | None = None
    api_version: str = "2023-06-01"
    show_progress: bool = True
    # Ask for thinking SUMMARIES to be streamed, so the Setup UI's step 04
    # can show a line of what the model is working on during the thinking
    # stretch -- minutes that otherwise show only a clock. A judgement call,
    # announced at INFO on the first call: on the models that take it
    # (`thinking_summaries_supported`) it changes what is returned, not
    # what is thought or billed. ATOO_AI_THINKING_SUMMARIES=0 turns it
    # off.
    thinking_summaries: bool = True
    # The models whose thinking / no-effort announcements have been made,
    # so each is said once per model rather than once per provider -- a
    # build now runs on more than one model.
    _announced: set = field(default_factory=set, init=False, repr=False, compare=False)
    _announced_no_effort: set = field(default_factory=set, init=False, repr=False,
                                      compare=False)
    _explicit_max_tokens: bool = field(default=False, init=False, repr=False, compare=False)
    # See ApiKeyProvider.build_log's docstring.
    build_log: dict = field(default_factory=dict, init=False, repr=False, compare=False)

    # Published rates per million tokens, read 2026-09-13. Only used to
    # turn a token count into a number someone can react to -- a run that
    # silently costs ten times the last one is the thing worth noticing,
    # and tokens alone do not make that obvious. An unlisted model prints
    # tokens and no dollars rather than a guess.
    PRICES = {
        "claude-opus-5": (5.0, 25.0),
        "claude-sonnet-5-5": (2.0, 10.0),
        "claude-sonnet-5": (2.0, 10.0),
        "claude-opus-5-5": (4.0, 20.0),
        "claude-haiku-4-5": (1.0, 5.0),
    }

    def __post_init__(self) -> None:
        self._explicit_max_tokens = self.max_tokens is not None
        if self.max_tokens is None:
            self.max_tokens = default_max_tokens(self.model)
        for role, name in self.role_models.items():
            if not isinstance(name, str) or not name.strip():
                raise AIProviderError(
                    f"{ROLE_MODEL_ENV.get(role, role)} must name a model, got {name!r}")
        # A level a role's model cannot take is a request the API would
        # refuse, so it is refused here, before a call is spent -- naming
        # the setting that asked for it. A model that takes no effort at
        # all (Haiku 4.5) is not refused: nothing is sent, and that is said
        # at INFO on the first call (`_announce_no_effort`).
        for role, level in [("generator", self.effort), *self.role_efforts.items()]:
            if level not in _CLAUDE_EFFORTS:
                raise AIProviderError(
                    f"{ROLE_EFFORT_ENV.get(role, role)} {level!r} is not one of "
                    f"{', '.join(_CLAUDE_EFFORTS)}")
            levels = effort_levels(self.model_for(role))
            if levels and level not in levels:
                raise AIProviderError(
                    f"{ROLE_EFFORT_ENV.get(role, role)} {level!r} is not a level "
                    f"{self.model_for(role)} accepts ({', '.join(levels)})")
        if self.thinking_budget is not None and (
                self.thinking_budget < 0
                or 0 < self.thinking_budget < MIN_THINKING_BUDGET):
            raise AIProviderError(
                f"{THINKING_BUDGET_ENV} must be 0 (off) or at least "
                f"{MIN_THINKING_BUDGET}, got {self.thinking_budget}")

    # -- per-role decisions ------------------------------------------------
    # Every one of these takes the call's `label`, because a build is no
    # longer one model: the generator's settings are not the critic's.

    def model_for(self, label: str = "") -> str:
        """The model a call with this `label` runs on: its own
        (`role_models`), or `model` for the generator and any other call."""
        return self.role_models.get(label, self.model)

    def max_tokens_for(self, label: str = "") -> int:
        """The output ceiling sent with this call. `max_tokens` as given
        (or the generator model's own limit); on a role whose model has a
        lower limit -- Haiku's 64K under a 128K ceiling -- that model's
        limit, since a ceiling above it is a 400, not a bigger budget."""
        model = self.model_for(label)
        if model == self.model:
            return self.max_tokens
        limit = default_max_tokens(model)
        return min(self.max_tokens, limit) if self._explicit_max_tokens else limit

    def effort_for(self, label: str = "") -> str | None:
        """The effort a call with this `label` is sent at, or None when
        the model it runs on takes no effort setting and none is sent."""
        if not effort_supported(self.model_for(label)):
            return None
        return self.role_efforts.get(label, self.effort)

    def thinking_budget_for(self, label: str = "") -> int | None:
        """The `budget_tokens` sent with this call, or None when none is:
        the adaptive models take no budget, the critic and the watchlist
        are not asked to think this way, and a budget of 0 is off. Kept
        below the call's own `max_tokens`, which it must be."""
        if label in READING_ROLES or not thinking_budget_supported(self.model_for(label)):
            return None
        budget = DEFAULT_THINKING_BUDGET if self.thinking_budget is None else self.thinking_budget
        if not budget:
            return None
        ceiling = self.max_tokens_for(label)
        if ceiling <= MIN_THINKING_BUDGET:
            return None
        return min(budget, ceiling - 1)

    def effort_announcement(self, roles) -> str | None:
        """One INFO line naming each role's model and effort, when any of
        `roles` (the calls a build is about to make besides the generator)
        runs on a different model, or at a different effort, from the
        generator -- None otherwise.

        The judgement made on the engineer's behalf (2026-09-27: the
        critic and the watchlist at `medium`; 2026-09-28: both on Haiku)
        is announced rather than silent, with the settings that change
        it, so a build that finds less than it used to can be traced to
        the line that says why."""
        generator = (self.model_for("generator"), self.effort_for("generator"))
        differs = [r for r in roles if (self.model_for(r), self.effort_for(r)) != generator]
        if not differs:
            return None

        def part(role: str, model_env: str) -> str:
            effort = self.effort_for(role)
            level = f"at {effort}" if effort else "no effort"
            return (f"{role} {self.model_for(role)} {level} "
                    f"({model_env}, {ROLE_EFFORT_ENV.get(role, ROLE_EFFORT_ENV['generator'])})")

        parts = [part("generator", "ATOO_AI_MODEL")]
        parts += [part(r, ROLE_MODEL_ENV.get(r, "ATOO_AI_MODEL")) for r in roles]
        # This line already says "no effort" for each model that takes
        # none, so `_announce_no_effort` does not say it again (FR-X.15c:
        # one fact, printed once).
        self._announced_no_effort.update(
            self.model_for(r) for r in ["generator", *roles] if not self.effort_for(r))
        return "NOTE model and effort by role: " + "; ".join(parts)

    def _announce_no_effort(self, model: str) -> None:
        if model in self._announced_no_effort or not self.show_progress \
                or effort_supported(model):
            return
        self._announced_no_effort.add(model)
        print(f"NOTE no effort sent: {model} does not take an effort setting, so "
              f"{', '.join(ROLE_EFFORT_ENV.values())} do not apply to it",
              file=sys.stderr, flush=True)

    def _who(self, label: str) -> str:
        """"claude-sonnet-5 (critic, effort medium)": the model, the role
        and the effort it ran at -- the three things a comparison of two
        runs' usage lines has to be able to tell apart."""
        model = self.model_for(label)
        effort = self.effort_for(label)
        inner = ", ".join(p for p in (label, f"effort {effort}" if effort else "") if p)
        return f"{model} ({inner})" if inner else model

    @staticmethod
    def _cached_request(system: str, user: str) -> tuple[list, object, int, int]:
        """`(system blocks, user content, characters before the last
        breakpoint, characters after it)`: the request's text with Anthropic's `cache_control`
        breakpoints on it (see `CACHE_TERMS` for the rules).

        One path for every role and every model. A `Prompt` user message
        gets one breakpoint after each of its groups; the system prompt
        (static, and sent first) carries the first breakpoint itself when
        the prompt has no true-static group of its own, and is otherwise
        covered by the first group's. A plain string user message (a call
        that has not been split into groups) gets the system breakpoint
        alone, so the system prompt is still cached. At most four are
        used: the system's or the first group's, then up to two more.
        Empty groups are left out (the API refuses an empty text block)."""
        groups = [g for g in getattr(user, "groups", ()) if g.strip()]
        system_block = {"type": "text", "text": system}
        if not groups or not getattr(user, "groups", ())[0].strip():
            system_block["cache_control"] = dict(_CACHE)
        if not groups:
            return [system_block], str(user), len(system), len(user)
        blocks = [{"type": "text", "text": g, "cache_control": dict(_CACHE)} for g in groups]
        tail = getattr(user, "tail", "")
        if tail.strip():
            blocks.append({"type": "text", "text": tail})
        return ([system_block], blocks, len(system) + sum(len(g) for g in groups), len(tail))

    def _cache_note(self, usage: dict, model: str, cached_chars: int, tail_chars: int) -> str:
        """What to say, beside the token count, when a call that asked for
        caching neither wrote nor read anything: the prefix is below the
        model's minimum (said with the size and the minimum), or nothing was
        reported although it was long enough. Empty when there is cache
        traffic or the model's minimum is not known."""
        if usage.get("cache_creation_input_tokens") or usage.get("cache_read_input_tokens"):
            return ""
        minimum = CACHE_TERMS.get(_undated(model), (0, 0))[1]
        if not minimum:
            return ""
        tail_tokens = int(tail_chars / CHARS_PER_TOKEN)
        prefix = max(0, input_total(usage) - tail_tokens) if input_total(usage) \
            else int(cached_chars / CHARS_PER_TOKEN)
        if prefix < minimum:
            return f"prefix ~{prefix:,} tokens, below the {minimum:,}-token minimum, not cached"
        # Long enough, and the API said so with zeros: nothing was written
        # either (a changed thinking or effort setting, or a host in
        # between that drops the field). A usage object with no cache keys
        # at all is not a claim, so it prints nothing.
        if "cache_creation_input_tokens" in usage or "cache_read_input_tokens" in usage:
            return "prefix long enough, but nothing written to or read from the cache"
        return ""

    def _report_usage(self, usage: dict, text_chars: int, label: str, *,
                      cached_chars: int = 0, tail_chars: int = 0) -> None:
        """One line per call: what it spent, and where it went.

        The where matters more than the total. Thinking is billed as output
        and, with display omitted (the default on these models), is never
        returned -- so a call can spend 32,000 output tokens and hand back
        6,000 tokens of plan with nothing on screen to explain the gap.
        Subtracting the text actually received names that spend.

        `label` is the caller's name for this call ("generator", "critic",
        ...), not the provider's own concept -- two calls against the same
        model print identical lines otherwise, and a real run does exactly
        that (generate, then critique): "claude-sonnet-5: 21,027 in, ..."
        twice over, with nothing saying which is which.
        """
        if not self.show_progress or not usage:
            return
        model = self.model_for(label)
        cost = claude_cost(model, usage, self.PRICES)
        line = _usage_line(self._who(label), usage, text_chars, None,
                           cost=(cost, "") if cost is not None else None,
                           cache_note=self._cache_note(usage, model, cached_chars, tail_chars))
        print(line, file=sys.stderr, flush=True)

    def _announce_thinking(self, model: str, *, summaries: bool, budget: int | None,
                           label: str = "") -> None:
        """Say once per model, at INFO, how its thinking was asked for --
        the judgement this provider makes about the request on the page's
        and the bill's behalf, and how to undo it.

        Only a state that is NOT the default is said (a
        build that printed a note for every call was far too noisy). Summaries requested is the
        default on every model that takes them, billed the same either
        way, and changes nothing on the desk, so it is not printed
        (ATOO_AI_THINKING_SUMMARIES=0 still turns it off). A critic
        or watchlist call on a budget model not thinking is how those
        roles are designed to run, so that is not printed either."""
        if model in self._announced or not self.show_progress:
            return
        if summaries:
            self._announced.add(model)
            return
        if not budget and label in READING_ROLES:
            # Expected: the critic and the watchlist are not given a
            # budget. Not marked announced, so a generator call on the
            # same model still says how ITS thinking was asked for.
            return
        self._announced.add(model)
        if budget:
            print(f"NOTE thinking enabled on {model} with a budget of {budget:,} tokens "
                  f"for the generator ({THINKING_BUDGET_ENV}; 0 turns it off); its text "
                  "streams to the page", file=sys.stderr, flush=True)
        elif self.thinking_summaries and thinking_budget_supported(model):
            print(f"NOTE thinking not enabled on {model} for this call: it thinks only "
                  f"when given a budget ({THINKING_BUDGET_ENV}), and the critic and the "
                  "watch-conditions draft are not", file=sys.stderr, flush=True)
        elif self.thinking_summaries:
            print(f"NOTE thinking summaries not requested: {model} does not take them "
                  "without a change to how it thinks, so the thinking stretch shows a "
                  "clock only", file=sys.stderr, flush=True)

    def complete(self, *, system: str, user: str,
                 response_schema: dict | None = None, label: str = "") -> str:
        """One call, constrained to `response_schema` where the decoder can
        take it -- and asked once more WITHOUT the schema if the API refuses
        the schema itself (a 400 before any generation, so it costs nothing).

        The reply schema (`plan_schema.REPLY_SCHEMA`, slice C of the
        cost reduction) is large, and the API's
        structured-output compiler has complexity limits that are not
        published in numbers. A refusal there must not fail every build:
        the reply is validated locally against the full schema either way,
        so what the retry loses is the guarantee of well-formedness, not
        any check. Said at INFO, with the API's own reason."""
        try:
            return self._complete_once(system=system, user=user,
                                       response_schema=response_schema, label=label)
        except AIProviderError as exc:
            if response_schema is None or not _schema_refused(str(exc)) \
                    or schema_check.anthropic_format(response_schema) is None:
                raise
            if self.show_progress:
                print(f"NOTE the API refused the reply schema for this call ({exc}); "
                      "asked again without it -- the reply is still checked against "
                      "the full plan format here", file=sys.stderr, flush=True)
            return self._complete_once(system=system, user=user,
                                       response_schema=None, label=label)

    def _complete_once(self, *, system: str, user: str,
                       response_schema: dict | None = None, label: str = "") -> str:
        # This role's model, effort and ceiling (`model_for`, `effort_for`,
        # `max_tokens_for`): a build runs on more than one model, and an
        # effort sent to a model that refuses the field is a 400.
        model = self.model_for(label)
        max_tokens = self.max_tokens_for(label)
        effort = self.effort_for(label)
        output_config: dict = {"effort": effort} if effort else {}
        self._announce_no_effort(model)
        if response_schema is not None:
            # Structured outputs, but only where Anthropic's decoder can
            # actually take the schema: `output_config.format` accepts a
            # SUBSET of JSON Schema, and anything outside it is a 400, not a
            # warning. anthropic_schema() projects onto that subset, or
            # returns None when the shape cannot be expressed there at all
            # (the plan format's name-keyed maps).
            #
            # Sending nothing is the honest answer to None, and it is done
            # quietly: every generated plan is validated
            # locally against the full schema regardless (generate.py), so
            # what is lost is the guarantee of well-formedness, not any
            # check on the content -- nothing the user needs to act on.
            constrained = (schema_check.anthropic_format(response_schema)
                           if reply_schema_sent(model) else None)
            if constrained is not None:
                output_config["format"] = {"type": "json_schema",
                                           "schema": constrained}
        system_blocks, content, cached_chars, tail_chars = self._cached_request(system, user)
        payload = {
            "model": model,
            "max_tokens": max_tokens,
            "system": system_blocks,
            "messages": [{"role": "user", "content": content}],
            # Streaming, for the same reason the Ollama provider streams.
            # A plan is minutes of work: thinking is on by default on these
            # models, and a touringband plan is ~6k tokens of JSON after
            # that. Non-streaming, the process sat in a blocking read with
            # no output and no CPU for the whole call -- indistinguishable
            # from a wedged connection, which is exactly how it was
            # reported. It also keeps a long generation from meeting an
            # idle-connection timeout somewhere in the middle.
            "stream": True,
        }
        if output_config:
            payload["output_config"] = output_config
        summaries = self.thinking_summaries and thinking_summaries_supported(model)
        budget = self.thinking_budget_for(label)
        if summaries:
            # Adaptive is what these models run when `thinking` is absent;
            # naming it is the only way to name `display`.
            payload["thinking"] = {"type": "adaptive", "display": "summarized"}
        elif budget:
            # A budget model thinks only when told to, and its thinking
            # text streams in full (`thinking_delta`), so the page shows it
            # the way it shows the api provider's reasoning.
            payload["thinking"] = {"type": "enabled", "budget_tokens": budget}
        self._announce_thinking(model, summaries=summaries, budget=budget, label=label)
        req = urllib.request.Request(
            f"{self.base_url.rstrip('/')}/v1/messages",
            data=json.dumps(payload).encode(),
            headers={
                "content-type": "application/json",
                "accept": "text/event-stream",
                "x-api-key": self.api_key,
                "anthropic-version": self.api_version,
            },
        )

        text_parts: list[str] = []
        thinking_chars = 0
        stop: str | None = None
        stop_details: dict = {}
        usage: dict = {}
        completed = ended = False
        progress = ModelCallProgress(label, model, enabled=self.show_progress,
                                     chars_per_token=CHARS_PER_TOKEN, effort=effort or "")
        halt = current_stop_signal()

        try:
            with _open(req, self.timeout, halt, note=self.show_progress) as resp:
                for raw in resp:
                    _check(halt)
                    line = raw.decode("utf-8", "replace").strip()
                    # SSE: "event:" names it, "data:" carries it, blank
                    # lines separate. Every payload we need is on a data
                    # line and names its own type, so the event line is
                    # redundant -- parse data only.
                    if not line.startswith("data:"):
                        continue
                    try:
                        event = json.loads(line[5:].strip())
                    except json.JSONDecodeError:
                        continue

                    kind = event.get("type")
                    if kind == "message_stop":
                        ended = True
                    elif kind == "message_start":
                        usage.update((event.get("message") or {}).get("usage") or {})
                    elif kind == "content_block_start":
                        # With thinking display omitted -- the default on
                        # these models -- a thinking block streams with
                        # EMPTY text, so its start is the only sign of it
                        # until the usage block at the end. It is enough to
                        # say "thinking" rather than "waiting".
                        block = event.get("content_block") or {}
                        if block.get("type") in ("thinking", "redacted_thinking"):
                            progress.thinking_started()
                    elif kind == "content_block_delta":
                        delta = event.get("delta") or {}
                        if delta.get("type") == "text_delta":
                            text = delta.get("text", "")
                            text_parts.append(text)
                            progress.add_text(len(text), text)
                        elif delta.get("type") == "thinking_delta":
                            # Empty with display omitted; a readable
                            # summary when it was asked for.
                            thought = delta.get("thinking", "") or ""
                            thinking_chars += len(thought)
                            if summaries:
                                # Shown, never counted: see
                                # ModelCallProgress.add_thinking_summary.
                                progress.add_thinking_summary(thought)
                            else:
                                progress.add_thinking(len(thought), thought)
                    elif kind == "message_delta":
                        delta = event.get("delta") or {}
                        stop = delta.get("stop_reason", stop)
                        stop_details = delta.get("stop_details") or stop_details
                        reported = event.get("usage") or {}
                        usage.update(reported)
                        # Cumulative, not a delta: the real output count so
                        # far, thinking included. The snapshot uses it in
                        # place of its character estimate from here on.
                        # (message_start's usage is NOT fed in: its
                        # output_tokens is a placeholder of 1 or so.)
                        if isinstance(reported.get("output_tokens"), int):
                            progress.set_usage(usage)
                    elif kind == "error":
                        # An error mid-stream arrives as an event, with a
                        # 200 already on the wire -- there is no exception
                        # to catch and nothing else says the reply is not
                        # the whole answer.
                        err = event.get("error") or {}
                        raise AIProviderError(
                            not_responding(f"the stream failed: {err.get('type')}: "
                                           f"{err.get('message')}", self.api_key),
                            partial_text="".join(text_parts),
                        )
            if not ended:
                # A connection closed cleanly mid-reply -- a proxy's idle
                # limit does this -- is not a reply.
                raise AIProviderError(not_responding(
                    f"the reply from {self.base_url} stopped before its end (no message_stop) "
                    f"after {len(''.join(text_parts)):,} characters -- the connection was "
                    "closed early", self.api_key), partial_text="".join(text_parts))
            completed = True
        except urllib.error.HTTPError as exc:
            # The body carries the actual reason (bad model name, a
            # parameter this model rejects); a bare "HTTP 400" would send
            # the reader to the wrong place entirely.
            detail = exc.read().decode(errors="replace")[:400]
            raise AIProviderError(not_responding(
                f"{self.base_url} answered HTTP {exc.code} {detail}", self.api_key)) from exc
        except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
            # Whatever arrived before the break is worth keeping: on a long
            # generation it is most of a plan, and throwing it away makes
            # the failure unexaminable.
            raise AIProviderError(
                not_responding(f"the call to {self.base_url} failed: {exc}"
                               + _unreachable_hint(exc, self.base_url), self.api_key),
                partial_text="".join(text_parts),
            ) from exc
        finally:
            # Before the usage line, so a redraw can never land on top of it.
            progress.finish(ok=completed and stop not in ("refusal", "max_tokens"),
                            usage=usage)
            self._report_usage(usage, len("".join(text_parts)), label,
                               cached_chars=cached_chars, tail_chars=tail_chars)
            if label:
                cost = claude_cost(model, usage, self.PRICES)
                self.build_log[label] = progress.build_log_entry(
                    model=model, effort=effort or None, cost=cost)

        if stop == "refusal":
            raise AIProviderError(not_responding(
                "Claude declined this request "
                f"(category {stop_details.get('category')!r}): "
                f"{stop_details.get('explanation')}", self.api_key))
        if stop == "max_tokens":
            # Silence here would be genuinely misleading: the caller
            # (extract.py / the generator) would receive a truncated JSON
            # document and report a parse error, sending whoever reads it
            # hunting for a malformed reply that is actually just cut off.
            raise AIProviderError(
                f"Claude's reply hit max_tokens ({max_tokens}) and is truncated. "
                "Check the usage line above before raising ATOO_AI_MAX_TOKENS: if "
                f"most of the spend was thinking, a lower "
                f"{ROLE_EFFORT_ENV.get(label, ROLE_EFFORT_ENV['generator'])} buys the "
                "room more cheaply than a bigger ceiling does",
                partial_text="".join(text_parts),
            )

        text = "".join(text_parts)
        if not text.strip():
            raise AIProviderError(not_responding(
                f"Claude returned no text (stop_reason {stop!r}, "
                f"{thinking_chars} characters of thinking)", self.api_key))
        return text


@dataclass
class OllamaProvider:
    """The offline option: a local Ollama server (matches spike_ai_
    conventions.py's call_ollama). No API key -- local Ollama has none."""
    model: str
    base_url: str = "http://localhost:11434"
    timeout: float = OLLAMA_TIMEOUT
    # Ollama's own default num_ctx is 4096 REGARDLESS of what the model
    # supports, and it silently truncates anything longer -- no error, no
    # warning, just a prompt with the end cut off and a reply that looks
    # like the model misunderstood the task.
    #
    # That default is smaller than this project's prompts, so it is always
    # set. `None` means size it from the actual prompt (see _auto_num_ctx),
    # which is the default because no fixed number is right: the prompt
    # grows with the domain knowledge and with the show (estimated
    # 2026-10-04: ~14.7k tokens for smallband, ~16.4k for festival, of
    # which ~9k is the system prompt), so any constant is either too small
    # for the big shows or wastes KV-cache memory on the small ones.
    #
    # Set an integer to pin it -- worth doing when RAM is tight, since KV
    # cache grows linearly with this and a 14B model at 32k can exceed a
    # 16GB machine.
    num_ctx: int | None = None
    # Don't auto-size past this. The model's own trained limit is checked
    # separately (_model_context_ceiling) and clamps lower with
    # a warning, so this only stops the estimate running away. It was
    # 32768 until 2026-10-04, when the knowledge file's growth pushed
    # every fixture's auto size past it (festival: ~43k wanted).
    num_ctx_ceiling: int = 65536
    #: The room the reply needs, in tokens, when the context is sized from the prompt. None: a
    #: whole plan, which is about as long as the prompt that describes the show. A short reply (an
    #: intent) sets it, so the window is not sized for a plan nobody asked for.
    reply_tokens: int | None = None
    num_predict: int = -1   # -1: generate until the model stops, not an arbitrary cap
    #: Sent with temperature 0, so a re-run of the same prompt on the same model and server gives
    #: the same reply (a screen is repeatable). `ATOO_AI_SEED`.
    seed: int = 42
    show_progress: bool = True
    #: Ask a thinking-capable model to think (True), not to (False), or leave it to the server
    #: (None: a model that can think does). `ATOO_AI_THINK`. Sent only when set.
    think: bool | None = None
    #: How long Ollama keeps the model loaded after this request ("30m"), or None to leave it to
    #: the server (5 minutes). `ATOO_AI_KEEP_ALIVE`; sent only when set. `atoo build --intent
    #: --intent-steps` sets it when nothing has, so the model and its cached prompt prefix stay
    #: loaded between the build's calls; the screen sets it for both Build arms alike.
    keep_alive: str | None = None

    # Cache for _model_context_ceiling: queried once per
    # instance, not once per request -- complete() can be called many
    # times against the same model (a generate+critic pass, or repeated
    # extraction calls), and /api/show answers the same thing every time.
    # `_checked` distinguishes "queried and came back unknown" from "never
    # queried yet", so a genuinely unknown ceiling (old Ollama, a model
    # /api/show has no info for) is also cached rather than re-fetched on
    # every call. Not real dataclass fields (init=False, compare=False) --
    # this is call-cached state, not part of the provider's identity.
    _ctx_ceiling: int | None = field(default=None, init=False, repr=False, compare=False)
    _ctx_ceiling_checked: bool = field(default=False, init=False, repr=False, compare=False)
    # See ApiKeyProvider.build_log's docstring.
    build_log: dict = field(default_factory=dict, init=False, repr=False, compare=False)

    def thinks(self) -> bool:
        """Whether this model will think before it answers: Ollama reports a `thinking`
        capability for it, and `think` has not turned it off. A thinking model spends its
        reply budget on the thinking first, so a cap on the reply (`num_predict`) that is fair
        for a model that answers at once would cut it off before it answers. False when the
        server cannot say."""
        if self.think is False:
            return False
        req = urllib.request.Request(
            f"{self.base_url.rstrip('/')}/api/show",
            data=json.dumps({"model": self.model}).encode(),
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read())
            return "thinking" in (data.get("capabilities") or [])
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError,
                AttributeError, TypeError, ValueError):
            return False

    def _model_context_ceiling(self) -> int | None:
        """The model's real, architectural context limit, per Ollama's own
        /api/show -- or None when that can't be determined.

        Why this exists: num_ctx above is a REQUEST, and Ollama
        honors it only up to what the model was trained with -- gemma2's
        hard ceiling is 8,192 tokens no matter what Atoo asks for.
        Requesting more isn't an error; Ollama just silently runs with less
        room than asked, and the only symptom is a done_reason=="length"
        truncation after a real wait, with nothing beforehand suggesting
        the requested size was ever going to matter. Checking first turns
        that into "told you before spending the time" instead.

        /api/show's model_info carries the ceiling under an
        architecture-prefixed key ("gemma2.context_length",
        "llama.context_length", ...) -- there is no fixed key name, so
        general.architecture must be read first and used to build it.

        None (not 0, not raised) means "couldn't tell": model_info absent,
        the architecture key absent, the architecture-prefixed context key
        absent (an older Ollama, or a model Ollama has incomplete info
        for), or the request itself failing outright (network, timeout,
        non-JSON, unexpected shape). This is a best-effort enhancement, not
        a hard dependency -- every one of those must fall back to today's
        behavior (send the computed num_ctx, let done_reason=="length"
        catch a real truncation downstream), never raise, and never be
        mistaken for "no limit"."""
        if self._ctx_ceiling_checked:
            return self._ctx_ceiling
        self._ctx_ceiling_checked = True
        req = urllib.request.Request(
            f"{self.base_url.rstrip('/')}/api/show",
            data=json.dumps({"model": self.model}).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read())
            model_info = data.get("model_info") or {}
            architecture = model_info.get("general.architecture")
            if not architecture:
                return None
            ceiling = model_info.get(f"{architecture}.context_length")
            if not isinstance(ceiling, int):
                return None
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError,
                AttributeError, TypeError, ValueError):
            # Any shape or transport failure here means "unknown", not "no
            # limit" and not "fail the caller" -- see the docstring above.
            return None
        self._ctx_ceiling = ceiling
        return ceiling

    def _auto_num_ctx(self, system: str, user: str) -> int:
        """Size the context window to this specific prompt plus room to answer.

        Token counts are estimated from character length: Ollama exposes no
        tokenizer endpoint, and pulling in a tokenizer would mean a vendor
        dependency per model family for a number that only needs to be
        approximately right and biased high.

        The ratio is measured, not guessed -- the server logged
        `task.n_tokens = 4739` for the 17,595-character touringband
        generator prompt, giving 3.71 chars/token. CHARS_PER_TOKEN below is
        deliberately lower than that, so the estimate overshoots.
        """
        prompt_tokens = (len(system) + len(user)) / CHARS_PER_TOKEN
        if self.reply_tokens is not None:
            wanted = int(prompt_tokens) + self.reply_tokens + 1024
        else:
            # The answer is a plan, and a plan is roughly as long as the prompt
            # that describes the show -- touringband: 4.7k prompt, 5.9k plan.
            # Doubling the prompt allowance covers that with margin.
            wanted = int(prompt_tokens * 2.5) + 2048
        # Rounded up to a power of two: Ollama reloads the model (and loses the prompt prefix it
        # had cached) whenever num_ctx changes, so a size that moved with every prompt cost a
        # reload a request -- a minute or more where the cached prefix answers in seconds. A few
        # fixed sizes keep one size for every request of the same kind in a run.
        size = 8192
        while size < wanted:
            size *= 2
        return min(size, self.num_ctx_ceiling)

    def _report_usage(self, usage: dict, text_chars: int, label: str) -> None:
        """The one-line spend report every provider prints, with Ollama's own
        counts (`prompt_eval_count`, `eval_count`) in it. A local model charges
        nothing, so the price is 0 and the line says `$0.00` -- what the
        `api` provider prints for a host priced at 0 -- and an eval's spend cap
        counts it like any other call instead of treating it as unpriced."""
        if not self.show_progress or not usage:
            return
        who = f"{self.model} ({label})" if label else self.model
        print(_usage_line(who, usage, text_chars, (0.0, 0.0)), file=sys.stderr, flush=True)

    def complete(self, *, system: str, user: str,
                 response_schema: dict | None = None, label: str = "") -> str:
        """Stream the reply, accumulating it.

        Streaming rather than a single blocking read, for two reasons that
        both came from a real hour-long run producing nothing at all:

        1. With stream=False, Ollama sends no bytes until the whole reply
           is ready, so `timeout` becomes a total-generation deadline
           enforced by a socket read that has been idle the entire time.
           A 7B model on CPU generates ~2.5 tokens/second; a plan is
           thousands of tokens. Streaming makes the timeout mean what a
           socket timeout should mean -- "the server has gone quiet" --
           instead of "generation took longer than expected".
        2. On any failure, a non-streaming call has nothing to show for
           the time spent. `partial_text` on the raised error carries
           whatever did arrive, which is the difference between "the model
           was looping" and "the model was merely slow" -- and those want
           opposite responses.
        """
        num_ctx = self.num_ctx if self.num_ctx is not None else self._auto_num_ctx(system, user)

        # Num_ctx above is only a request. Ollama honors it up
        # to the model's real architectural limit and silently runs with
        # less when it's exceeded -- no error, just a done_reason=="length"
        # truncation after the wait. Check the real ceiling (cached, so
        # this costs one /api/show per model, not one per call) and act on
        # it now, before spending a network round-trip on a request that's
        # already provably doomed.
        ceiling = self._model_context_ceiling()
        if ceiling is not None and num_ctx > ceiling:
            prompt_tokens = (len(system) + len(user)) / CHARS_PER_TOKEN
            # Same floor _auto_num_ctx treats as the minimum room a reply
            # needs. Below that much headroom under the real ceiling, the
            # prompt alone leaves no plausible room to answer -- sending it
            # anyway would only spend the wait to rediscover what's already
            # knowable: this model cannot hold this much context, period.
            if prompt_tokens + 2048 > ceiling:
                raise AIProviderError(
                    f"{self.model!r}'s real context limit is {ceiling:,} tokens "
                    "(from Ollama's /api/show), and this prompt alone is already "
                    f"~{int(prompt_tokens):,} tokens -- it cannot fit regardless of "
                    "ATOO_AI_NUM_CTX. Use a smaller model or shorten the input."
                )
            print(
                f"warning: requested num_ctx {num_ctx:,} exceeds {self.model!r}'s "
                f"real context limit of {ceiling:,} tokens (from Ollama's "
                f"/api/show) -- clamping to {ceiling:,}. Raising ATOO_AI_NUM_CTX "
                "further will not help; this model cannot use more context than that.",
                file=sys.stderr,
            )
            num_ctx = ceiling

        payload = {
            "model": self.model,
            "messages": chat_messages(system, user),
            "stream": True,
            "options": {
                "temperature": 0,
                "seed": self.seed,
                "num_ctx": num_ctx,
                "num_predict": self.num_predict,
            },
        }
        if self.think is not None:
            payload["think"] = self.think
        if self.keep_alive is not None:
            payload["keep_alive"] = self.keep_alive
        if response_schema is not None:
            # llama.cpp compiles this to a grammar and constrains sampling.
            # Note the cost: a large grammar measurably slows generation on
            # CPU, which is already the bottleneck here.
            payload["format"] = response_schema
        req = urllib.request.Request(
            f"{self.base_url.rstrip('/')}/api/chat",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )

        chunks: list[str] = []
        done_reason: str | None = None
        usage: dict = {}
        thinking_chars = 0
        completed = ended = False
        progress = ModelCallProgress(label, self.model, enabled=self.show_progress,
                                     chars_per_token=CHARS_PER_TOKEN)
        halt = current_stop_signal()
        try:
            with _open(req, self.timeout, halt, note=self.show_progress) as resp:
                for raw_line in resp:
                    _check(halt)
                    line = raw_line.strip()
                    if not line:
                        continue
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError as exc:
                        raise AIProviderError(not_responding(
                            f"Ollama sent a line that isn't JSON: {line[:200]!r}")) from exc
                    if event.get("error"):
                        raise AIProviderError(not_responding(f"Ollama reported: {event['error']}"))
                    message = event.get("message") or {}
                    content = message.get("content", "") or ""
                    chunks.append(content)
                    progress.add_text(len(content), content)
                    # A thinking-capable model on a recent Ollama streams
                    # its reasoning in a separate `thinking` field. It is
                    # not part of the reply, and never was -- but it is
                    # the model working, and worth counting as such.
                    thought = message.get("thinking")
                    if isinstance(thought, str) and thought:
                        thinking_chars += len(thought)
                        progress.add_thinking(len(thought), thought)
                    if event.get("done"):
                        done_reason = event.get("done_reason")
                        # The final event carries Ollama's own counts.
                        usage = ollama_usage(event)
                        ended = True
                        break
            if not ended:
                # Ended cleanly without the `done` event: cut off, not
                # finished.
                raise AIProviderError(not_responding(
                    f"the reply from {self.base_url} stopped before its end (no `done`) "
                    f"after {sum(len(c) for c in chunks):,} characters -- the connection "
                    "was closed early"), partial_text="".join(chunks))
            completed = True
        except AIProviderError:
            raise
        except urllib.error.HTTPError as exc:
            # The body carries the actual reason (a model tag that hasn't
            # been pulled, a malformed request) -- a bare "HTTP 404" sends
            # the reader looking in the wrong place entirely, the same
            # fix ClaudeProvider's own HTTPError branch above already
            # applies. HTTPError is a URLError subclass, so this must
            # come before the generic except below to be reached at all.
            detail = exc.read().decode(errors="replace")[:400]
            raise AIProviderError(not_responding(
                f"{self.base_url} answered HTTP {exc.code} {detail} "
                f"(after {sum(len(c) for c in chunks)} characters)"),
                partial_text="".join(chunks),
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException,
                KeyError) as exc:
            raise AIProviderError(not_responding(
                f"the call to {self.base_url} failed after "
                f"{sum(len(c) for c in chunks)} characters: {exc}"),
                partial_text="".join(chunks),
            ) from exc
        finally:
            progress.finish(ok=completed and done_reason != "length", usage=usage)
            if label:
                self.build_log[label] = progress.build_log_entry()

        text = "".join(chunks)
        self._report_usage(usage, len(text), label)
        if self.show_progress:
            # The window this request ran with: a request whose size differs from its neighbours'
            # made Ollama reload the model, which is what an eval's per-case time needs to show.
            print(f"  num_ctx {num_ctx:,} for {self.model} ({label or 'call'})", file=sys.stderr, flush=True)
        out = (usage or {}).get("output_tokens")
        prompt_tokens = (usage or {}).get("input_tokens", 0) + (usage or {}).get("cache_read_input_tokens", 0)
        thought = (f"; {thinking_chars:,} characters of it were thinking (ATOO_AI_THINK=off turns "
                   "thinking off)" if thinking_chars else "")
        if not text.strip():
            if done_reason == "length":
                # A thinking model can spend the whole window thinking and answer nothing: say so,
                # with the numbers, not just that the AI did not respond.
                raise AIProviderError(not_responding(
                    f"Ollama returned no answer from model {self.model!r}: it stopped at a limit "
                    f"(done_reason 'length') after {out if isinstance(out, int) else '?'} tokens"
                    f"{thought}, with the prompt at {prompt_tokens:,} of the {num_ctx:,}-token context "
                    "window. Raise ATOO_AI_NUM_CTX, or turn thinking off"))
            raise AIProviderError(not_responding(
                f"Ollama returned an empty reply from model {self.model!r}" + thought))
        if done_reason == "length":
            # The context window (num_ctx bounds prompt + reply together) or
            # num_predict ran out mid-generation, not the model choosing to
            # stop. Silence here once produced a confusing failure: a plan cut off
            # right before its last few keys gets end-of-document repaired
            # into something that *parses*, then fails schema validation
            # with "missing required field 'outputs'" and no hint that the
            # model never got the chance to write it. Raising here, before
            # that repair, names the actual cause instead.
            capped = self.num_predict and self.num_predict > 0 and isinstance(out, int) \
                and out >= self.num_predict - 8
            which = (f"it hit the reply cap (num_predict {self.num_predict:,} tokens, the "
                     f"reply's own limit or ATOO_AI_NUM_PREDICT), not the context window "
                     f"({num_ctx:,} tokens)" if capped else
                     f"it ran out of context window ({num_ctx:,} tokens, prompt plus reply; "
                     "raise ATOO_AI_NUM_CTX so both fit)")
            raise AIProviderError(
                f"Ollama's reply was cut off (done_reason 'length') before {self.model!r} "
                f"finished, after {out if isinstance(out, int) else '?'} tokens{thought}: {which}.",
                partial_text=text,
            )
        return text


def ollama_usage(event: dict) -> dict:
    """The usage of an Ollama call from its final event, in the keys every provider's usage uses.

    `prompt_eval_count` is the WHOLE prompt whether or not Ollama's prompt cache held some of it
    (Ollama keeps it as the logical input total, by design). What the cache held is
    `prompt_eval_cached_count` (Ollama v0.33.3 and later); it is recorded as Claude's cache reads
    are -- `cache_read_input_tokens`, with `input_tokens` the rest -- so `input_total` is still the
    whole prompt and the usage line shows the split. `prompt_eval_duration` (nanoseconds) is the
    time the prompt took to read, `prompt_eval_ms`: on an Ollama that does not report the cached
    count it is the only sign of the cache, a prompt read from the cache taking a fraction of the
    time of one read anew."""
    total, cached = event.get("prompt_eval_count"), event.get("prompt_eval_cached_count")
    usage: dict = {}
    if isinstance(total, int):
        if isinstance(cached, int) and 0 < cached <= total:
            usage.update(input_tokens=total - cached, cache_read_input_tokens=cached)
        else:
            usage["input_tokens"] = total
    if isinstance(event.get("eval_count"), int):
        usage["output_tokens"] = event["eval_count"]
    if isinstance(event.get("prompt_eval_duration"), (int, float)):
        usage["prompt_eval_ms"] = round(event["prompt_eval_duration"] / 1e6, 1)
    return usage


@dataclass
class FakeProvider:
    """A recorded/canned provider for tests -- every call is appended to
    `calls` so a test can assert extraction didn't re-invoke the model
    (the caching contract in extract.py). `responses_by_input` looks up a
    canned response by the exact `user` text given; `response` is a
    single fallback used when no exact match is found. Raises
    AIProviderError, same as a real provider would on failure, if neither
    is configured -- a test that forgets to set one up fails loudly
    rather than silently returning something misleading."""
    response: str | None = None
    responses_by_input: dict[str, str] = field(default_factory=dict)
    calls: list[tuple[str, str]] = field(default_factory=list)
    schemas: list[dict | None] = field(default_factory=list)
    labels: list[str] = field(default_factory=list)
    # Opt-in: play the answer back as a stream, through the same
    # ModelCallProgress the real providers use, so a test (or a Setup UI
    # smoke run) can watch progress without a model. `stream_chunks` > 0
    # turns it on: that many pieces of `thinking_chars` of pretend
    # reasoning first, then the reply in that many pieces, `chunk_delay`
    # seconds apart. Off by default -- every existing caller gets exactly
    # what it always got, instantly and silently.
    stream_chunks: int = 0
    thinking_chars: int = 0
    chunk_delay: float = 0.0
    model: str = "fake"
    # Optional pretend thinking TEXT, played back across the thinking
    # chunks as a summary would be -- for the live view's thinking line.
    thinking_text: str = ""
    # When true, `thinking_text` is played back through
    # `add_thinking_summary` (a real SUMMARY, as Claude's `display:
    # "summarized"` sends) rather than `add_thinking` (raw reasoning) --
    # so a test can produce a `meta.build_log` without a real model call.
    # False by default: existing callers get exactly what they always got.
    summarized_thinking: bool = False
    # See ApiKeyProvider.build_log's docstring.
    build_log: dict = field(default_factory=dict, init=False, repr=False, compare=False)

    def complete(self, *, system: str, user: str,
                 response_schema: dict | None = None, label: str = "") -> str:
        self.calls.append((system, user))
        self.schemas.append(response_schema)
        self.labels.append(label)
        # Honours a run's Stop exactly as the real providers do: a call
        # started after a stop never answers.
        halt = current_stop_signal()
        _check(halt)
        if user in self.responses_by_input:
            text = self.responses_by_input[user]
        elif self.response is not None:
            text = self.response
        else:
            raise AIProviderError("FakeProvider has no response configured for this input")
        if self.stream_chunks > 0:
            self._play(text, label, halt)
        return text

    def _play(self, text: str, label: str, stop: StopSignal | None = None) -> None:
        progress = ModelCallProgress(label, self.model, chars_per_token=CHARS_PER_TOKEN)
        n = self.stream_chunks

        def pause() -> None:
            # A stop wakes the pause at once, as closing a socket wakes a
            # blocked read in the real providers.
            if stop is not None:
                stop.wait(self.chunk_delay)
                _check(stop)
            else:
                time.sleep(self.chunk_delay)

        ok = False
        try:
            if self.thinking_chars or self.thinking_text:
                progress.thinking_started()
                piece = max(1, -(-len(self.thinking_text) // n)) if self.thinking_text else 0
                for i in range(n):
                    pause()
                    words = self.thinking_text[i * piece:(i + 1) * piece] if piece else ""
                    if self.summarized_thinking:
                        progress.add_thinking_summary(words)
                    else:
                        progress.add_thinking(len(words) if words else
                                              self.thinking_chars // n
                                              + (1 if i < self.thinking_chars % n else 0), words)
            size = max(1, -(-len(text) // n))
            for start in range(0, len(text), size):
                pause()
                progress.add_text(len(text[start:start + size]), text[start:start + size])
            ok = True
        finally:
            progress.finish(ok=ok)
            if label:
                self.build_log[label] = progress.build_log_entry(model=self.model)


def _price(env: Mapping[str, str], name: str) -> float | None:
    """A dollars-per-million-tokens setting: None when unset, an
    AIProviderError naming the variable when it is not a number >= 0."""
    raw = (env.get(name) or "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        value = float("nan")
    if not value >= 0 or value == float("inf"):
        raise AIProviderError(
            f"{name} must be a number of dollars per million tokens, 0 or more, got {raw!r}")
    return value


def provider_from_env(env: Mapping[str, str] | None = None, *,
                      show_dir: "str | os.PathLike | None" = None) -> AIProvider:
    """Build a provider from environment variables -- the CLI's (and any
    other caller's) default way to configure one, so no call site has to
    know provider-specific setup:

      ATOO_AI_PROVIDER    "claude" (default), "ollama", or "api"
      ATOO_AI_MODEL       model name; defaults per provider below
      ATOO_AI_BASE_URL    default per provider below
      ATOO_AI_API_KEY     required for "claude" and "api"; for
                               "claude", ANTHROPIC_API_KEY also works, so a
                               machine that already has one set needs no
                               atoo-specific configuration
      ATOO_AI_NUM_CTX     "ollama" only: context window. Unset means
                               size it from the actual prompt, which is what
                               you want unless RAM is tight. Ollama's own
                               default is 4096 and it truncates silently --
                               see OllamaProvider.num_ctx
      ATOO_AI_KEEP_ALIVE  "ollama" only: how long the server keeps the
                               model loaded after a request ("30m"); unset,
                               the server's own default (5 minutes)
      ATOO_AI_SEED        "ollama" only: the sampling seed sent with
                               temperature 0 (default 42), so a re-run is
                               repeatable
      ATOO_AI_NUM_PREDICT "ollama" only: caps the REPLY length itself,
                               independent of context window size -- catches
                               a model stuck looping with a fast,
                               clear error instead of a silent multi-hour
                               runaway. Unset means unlimited (-1), today's
                               behavior; see OllamaProvider.num_predict
      ATOO_AI_TIMEOUT     every provider: seconds of silence before a call
                               is given up on; default 120 on "ollama" (CPU
                               inference on a full plan needs far more), 600
                               on "claude" and "api"
      ATOO_AI_EFFORT      "claude" only: low|medium|high|xhigh|max, the
                               generator's; default high
      ATOO_AI_CRITIC_EFFORT
                               "claude" only: the critic's (--critic) effort,
                               same levels; default medium
      ATOO_AI_WATCHLIST_EFFORT
                               "claude" only: the watchlist draft's effort,
                               same levels; default medium. None of the three
                               is sent to a model that takes no effort
                               (Haiku 4.5), and that is said at INFO
      ATOO_AI_CRITIC_MODEL, ATOO_AI_WATCHLIST_MODEL
                               "claude" only: the model the critic and the
                               watchlist draft run on, each claude-haiku-4-5
                               by default; set one to ATOO_AI_MODEL's
                               value to run that role on the generator's
                               model. Announced on the `INFO model and
                               effort by role` line
      ATOO_AI_THINKING_BUDGET
                               "claude" only: `budget_tokens` for the
                               generator on a model that thinks only when
                               given a budget (Haiku 4.5); default 16000,
                               0 turns it off. The adaptive models ignore it
      ATOO_AI_MAX_TOKENS  "claude": default the model's own
                               output limit: 128000 (64000 on Haiku). A
                               role on a model with a lower limit is sent
                               that limit
      ATOO_AI_THINKING_SUMMARIES
                               "claude" only: on by default; 0 (or off,
                               false, no) stops asking for the thinking
                               summaries step 04 shows while the model
                               thinks -- see ClaudeProvider.thinking_summaries
      ATOO_AI_STREAM      "api" only: on by default; 0 asks the host
                               for one JSON body instead of a stream, and
                               step 04 then has no live text to show
      ATOO_AI_STRUCTURED  "api" only: on by default; 0 stops sending the
                               reply schema as `response_format` (strict
                               `json_schema`). A host that refuses it is
                               asked again without it either way, at INFO
      ATOO_AI_REASONING_EFFORT
                               "api" only: sent as `reasoning_effort` (low,
                               medium, high -- the host's own words) to a
                               model that reasons; unset sends nothing. A
                               host that does not know it is asked again
                               without it, at INFO
      ATOO_AI_MAX_TOKENS  "api": sent as `max_completion_tokens`, which a
                               reasoning model counts its hidden tokens
                               in; unset sends none
      ATOO_AI_PRICE_CACHED
                               "api" only: dollars per million CACHED input
                               tokens, used when the host reports them
                               (`prompt_tokens_details.cached_tokens`) and
                               the other two prices are set. A host that
                               reports its own cost (xAI's
                               `cost_in_usd_ticks`) is believed instead
      ATOO_AI_PRICE_IN, ATOO_AI_PRICE_OUT
                               "api" only: the host's rates in dollars per
                               million input and output tokens, BOTH or
                               NEITHER (one alone is an AIProviderError, as
                               is a value that is not a number >= 0). They
                               turn the usage line into `... -- $x.xx` and
                               fill the build log's `cost`, which is what
                               the live eval's --cap counts. With neither,
                               the line says `no price set` and the cost is
                               None: the rates of a host are not known here
                               and are never guessed

    **Claude is the default** (changed 2026-10-01). It was
    Ollama from 2026-09-10, so a build would work offline -- but a build
    happens ahead of time at the shop, where there is internet, and
    every build since has run on Claude: with nothing set, a user got a
    local llama3.1 they never chose. Watch, apply, verify and audit take
    no model at all, so the offline venue is unaffected. A local model is
    still one variable away: ATOO_AI_PROVIDER=ollama.

    With no key, the default refuses with the two ways forward (set
    ANTHROPIC_API_KEY, or choose Ollama) rather than quietly falling back
    to a model nobody asked for.

    Raises AIProviderError -- not a bare exception a caller has to guess
    the meaning of -- when the "api" backend is selected without a key."""
    env = os.environ if env is None else env
    backend = (env.get("ATOO_AI_PROVIDER", "").strip() or "claude").lower()
    model = env.get("ATOO_AI_MODEL")

    if backend == "ollama":
        raw_ctx = env.get("ATOO_AI_NUM_CTX")
        try:
            num_ctx = int(raw_ctx) if raw_ctx else None
        except ValueError as exc:
            raise AIProviderError(
                f"ATOO_AI_NUM_CTX must be an integer, got {raw_ctx!r}"
            ) from exc
        raw_num_predict = env.get("ATOO_AI_NUM_PREDICT")
        try:
            # Unlike num_ctx's None-means-auto, the unset default here must
            # match OllamaProvider.num_predict's own dataclass default
            # (-1, "generate until the model stops") -- this is strictly
            # additive/opt-in, not a new default that could
            # truncate a legitimately large show's plan.
            num_predict = int(raw_num_predict) if raw_num_predict else -1
        except ValueError as exc:
            raise AIProviderError(
                f"ATOO_AI_NUM_PREDICT must be an integer, got {raw_num_predict!r}"
            ) from exc
        raw_seed = env.get("ATOO_AI_SEED")
        try:
            seed = int(raw_seed) if raw_seed else 42
        except ValueError as exc:
            raise AIProviderError(f"ATOO_AI_SEED must be an integer, got {raw_seed!r}") from exc
        raw_think = (env.get("ATOO_AI_THINK") or "").strip().lower()
        if raw_think and raw_think not in ("0", "1", "true", "false", "on", "off", "yes", "no"):
            raise AIProviderError(f"ATOO_AI_THINK must be on or off, got {raw_think!r}")
        return OllamaProvider(
            model=model or "llama3.1",
            base_url=env.get("ATOO_AI_BASE_URL", "http://localhost:11434"),
            num_ctx=num_ctx,
            num_predict=num_predict,
            seed=seed,
            keep_alive=(env.get("ATOO_AI_KEEP_ALIVE") or "").strip() or None,
            think=None if not raw_think else raw_think in ("1", "true", "on", "yes"),
            timeout=_timeout(env, OLLAMA_TIMEOUT),
        )
    if backend == "claude":
        # ANTHROPIC_API_KEY is the name every other Anthropic tool uses; a
        # machine that already has one shouldn't need a second variable
        # holding the same secret.
        api_key = env.get("ATOO_AI_API_KEY") or env.get("ANTHROPIC_API_KEY")
        if not api_key:
            raise AIProviderError(
                "a build needs a model: the default is Claude, which needs an API key in "
                "ANTHROPIC_API_KEY (or ATOO_AI_API_KEY) -- or set "
                "ATOO_AI_PROVIDER=ollama to use a local Ollama model instead"
            )
        try:
            raw = env.get("ATOO_AI_MAX_TOKENS")
            max_tokens = int(raw) if raw and raw.strip() else None
        except ValueError as exc:
            raise AIProviderError(
                f"ATOO_AI_MAX_TOKENS must be an integer, got "
                f"{env.get('ATOO_AI_MAX_TOKENS')!r}"
            ) from exc
        # One effort per role (ROLE_EFFORT_ENV): ATOO_AI_EFFORT is the
        # generator's, as it always was; the critic and the watchlist draft
        # each have their own, defaulting to `medium`. Each is checked
        # against the same list, and against what the model accepts in
        # ClaudeProvider.__post_init__.
        efforts: dict[str, str] = {}
        for role, var in ROLE_EFFORT_ENV.items():
            raw_effort = env.get(var, "")
            level = (raw_effort.strip() or ROLE_EFFORT_DEFAULTS[role]).lower()
            if level not in _CLAUDE_EFFORTS:
                raise AIProviderError(
                    f"{var} {raw_effort.strip()!r} is not one of {', '.join(_CLAUDE_EFFORTS)}"
                )
            efforts[role] = level
        effort = efforts.pop("generator")
        # One model per reading role (ROLE_MODEL_ENV), Haiku unless told
        # otherwise; the generator's is ATOO_AI_MODEL as it always was.
        role_models = {
            role: (env.get(var, "").strip() or ROLE_MODEL_DEFAULTS.get(role))
            for role, var in ROLE_MODEL_ENV.items()}
        # A role with no default and no setting runs on `model`.
        role_models = {role: name for role, name in role_models.items() if name}
        try:
            raw_budget = env.get(THINKING_BUDGET_ENV)
            thinking_budget = int(raw_budget) if raw_budget and raw_budget.strip() else None
        except ValueError as exc:
            raise AIProviderError(
                f"{THINKING_BUDGET_ENV} must be an integer, got {raw_budget!r}") from exc
        return ClaudeProvider(
            api_key=api_key,
            model=model or DEFAULT_MODEL,
            base_url=env.get("ATOO_AI_BASE_URL", "https://api.anthropic.com"),
            max_tokens=max_tokens,
            effort=effort,
            role_efforts=efforts,
            role_models=role_models,
            thinking_budget=thinking_budget,
            thinking_summaries=_flag(env.get("ATOO_AI_THINKING_SUMMARIES")),
            timeout=_timeout(env, CLAUDE_TIMEOUT),
        )

    if backend != "api":
        raise AIProviderError(
            f"unknown ATOO_AI_PROVIDER {backend!r} -- expected 'ollama', 'claude' or 'api'"
        )

    api_key = env.get("ATOO_AI_API_KEY")
    if not api_key:
        raise AIProviderError(
            "ATOO_AI_API_KEY is required for the 'api' provider -- unset "
            "ATOO_AI_PROVIDER to use the default, Claude, instead"
        )
    price_in, price_out = (_price(env, PRICE_IN_ENV), _price(env, PRICE_OUT_ENV))
    api_timeout = _timeout(env, API_TIMEOUT)
    try:
        raw_max = env.get("ATOO_AI_MAX_TOKENS")
        api_max_tokens = int(raw_max) if raw_max and raw_max.strip() else None
    except ValueError as exc:
        raise AIProviderError(
            f"ATOO_AI_MAX_TOKENS must be an integer, got {env.get('ATOO_AI_MAX_TOKENS')!r}"
        ) from exc
    return ApiKeyProvider(
        api_key=api_key,
        model=model or "gpt-4o-mini",
        base_url=env.get("ATOO_AI_BASE_URL", "https://api.openai.com"),
        stream=_flag(env.get("ATOO_AI_STREAM")),
        structured=_flag(env.get("ATOO_AI_STRUCTURED")),
        reasoning_effort=(env.get("ATOO_AI_REASONING_EFFORT", "").strip() or None),
        max_tokens=api_max_tokens,
        price_in=price_in,
        price_out=price_out,
        price_cached=_price(env, PRICE_CACHED_ENV),
        timeout=api_timeout,
        conv_id=conv_id_for(show_dir),
    )
