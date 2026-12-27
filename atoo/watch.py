"""FR-6.4 proof of concept: "continuous audit" -- O4's static, comparative
check (`atoo.audit`), re-run against a live console on an interval
instead of once, surfacing only what *changed* since the last read (a
finding that just started applying, or just stopped) rather than restating
the same finding every cycle.

WING's OSC protocol has no general change-notification mechanism -- only
one event subscription that auto-expires after 10 seconds
(`WING_Remote-Protocols-3.1-03.pdf` p16, p30), and "one" is literal:
"WING's OSC remote protocol enables only one (1) subscription to data ...
at any given time", handed to the last requester. Taking it would take it
from whatever else is holding it, and we would then stop receiving
silently the moment anything took it back.

**What else on a desk might hold it is narrower than this paragraph used
to claim.** As established 2026-09-23: **WING-Edit does not use OSC** -- it
speaks the native binary protocol on TCP 2222, so it is not
a competitor for the subscription at all. Mixing Station's OSC mode is a
genuine hazard, and so is any other OSC client on the network, including
a second copy of this tool.

"Continuous" here means polling: read the same address set
`atoo.audit.read_console_state` already reads, on an interval, and
diff. This is a deliberate, simpler answer than a push architecture, not
a missed opportunity -- the protocol doesn't offer one that can be
scoped, and the one it does offer can be taken away without notice.

**Could a poll simply read less?** `atoo.watch_scope` answers that
with measured numbers rather than an estimate. The rules
`watch` runs read 3,893 of a Compact's 6,197 addresses, so a scoped
per-leaf pass is ~26s against ~41s -- better, and still six times the 3-4
second budget -- and it saves the node-dump read (the default) nothing at all,
because the leaves it drops live inside object nodes the read still has
to fetch. Scoping alone does not make `watch` responsive. That module is
not wired into the read path for exactly that reason; see its docstring.

**Names are read at Start and refreshed, not read every pass** (2026-10-01). A node dump cannot carry a name
(`audit.DUMP_UNSAFE_LEAVES`), so on a Compact the 88 strip, bus, DCA and
mute-group names -- plus the second pass's ~26 source-socket names --
were separate requests every pass: about a third of a pass's requests.
`refreshing_names` reads them on the first pass (the baseline Start
takes, which scoped names resolve against) and then every
`DEFAULT_NAME_REFRESH` passes; the passes between carry the last names
read, so every rule still sees a complete state. A socket a strip was
patched to since the last refresh is read the pass it appears. The cost
is that a rename reaches the in-use and duplicate-name rules only at the
next refresh, and every pass's findings carry one INFO, W001, saying
so. `atoo watch --name-refresh 1` reads them every pass, as before.

Session-based and read-only (FR-6.7, O6's own scope): this module never
writes to a console, holds no state between separate runs, and stops the
instant the caller stops iterating it -- there is no background service.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field, fields, replace
from datetime import datetime, timezone
from typing import Callable, Iterator, Mapping

from atoo.audit import (RUNS_WATCH, AuditRule, ConsoleState, DEFAULT_RULES, Finding,
                             RuleInfo, SEVERITY_ORDER, names_read, rule_groups, run_audit,
                             shared_sentence)
from atoo.diagnostics import Diagnostic, Severity

#: How many passes a live watch goes between reading names.
#: Chosen for a refresh about every 30 seconds at the measured cycle: a
#: node-dump pass took 4.8s on a WING Compact (A11, 2026-09-24), about
#: 1s less without its names, plus the default 2s `--interval` -- so one
#: refresh pass of ~6.8s and four of ~5.9s is ~30s. 1 reads names every
#: pass, which is what every watch did before this.
DEFAULT_NAME_REFRESH = 5

#: The refresh interval's target, in seconds, for the INFO's wording.
NAME_REFRESH_TARGET_SECONDS = 30

#: The INFO a watch carries while its names are refreshed rather than
#: read every pass. Not in `audit.DEFAULT_RULES`: it is a fact about how
#: the session reads, not a check over console state -- the same
#: standing as `audit.SCOPE_SUMMARY_RULE_ID`.
NAME_REFRESH_RULE_ID = "W001"

#: The INFO a live watch carries about its clip detection:
#: that it is listening, or why it is not. A fact about the session, like
#: W001, not a check over console state.
CLIP_STATUS_RULE_ID = "W002"

FindingKey = tuple

#: Every watch condition's rule id starts with this
#: (`watch_conditions.build_watch_rules`).
CONDITION_RULE_PREFIX = "WATCH:"


@dataclass(frozen=True)
class WatchNote(Diagnostic):
    """A fact about the watch session itself, not about the desk: which strip a scoped name resolved to at Start, that a
    condition is read as a position or as MAIN 1, that a scoped name
    matched nothing and is not watched, that names are refreshed rather
    than read every pass (W001).

    It is a `Diagnostic` like any finding, so `atoo watch` prints it
    at its severity exactly as before. The Watch page does not put it in
    the alert table -- the table is what is wrong on the desk -- but in a
    status line under the Watch header (`present_findings`), where
    `group` and `summary` give it a short form: `Resolved at Start` /
    `DCA Band -> DCA 1`. The full sentence stays in `message`."""

    group: str = ""
    summary: str = ""


def watch_note(finding: Diagnostic, group: str, summary: str) -> WatchNote:
    """`finding`, as a `WatchNote` with its short form."""
    return WatchNote(**{f.name: getattr(finding, f.name) for f in fields(Diagnostic)},
                     group=group, summary=summary)


@dataclass
class PresentedFindings:
    """One reading's findings as the Watch page shows them
    (`present_findings`): `alerts` for the table, `notes` for the status
    line, and `folded` -- each condition finding's key to the built-in
    findings shown under its row instead of in rows of their own."""

    alerts: list[Finding]
    notes: list[WatchNote]
    folded: dict[FindingKey, list[Finding]] = field(default_factory=dict)


#: Plan-bound rules that host a row the way a watch condition does: CV015 says an FX bus is bypassed, so E003 (and E001)
#: about the same insert fold under it rather than repeat it.
PLAN_HOST_RULE_IDS = frozenset({"CV015"})


def _is_host(f: Finding) -> bool:
    return f.rule_id.startswith(CONDITION_RULE_PREFIX) or f.rule_id in PLAN_HOST_RULE_IDS


def present_findings(findings: list[Finding]) -> PresentedFindings:
    """Split one reading's findings the way the Watch page shows them.

    - **Notes leave the table**: a `WatchNote` is status
      about the session, not an alert, and goes to `notes`.
    - **One fault, one row**: a built-in finding whose
      addresses are all cited by a firing `WATCH:` condition -- the same
      strip and field, `/dca/1/fdr` for CH002 and a `fader_db`
      condition on DCA 1 -- is folded under the condition's row. The
      engineer wrote that condition about that strip, so theirs is the
      row that matters, at the severity they gave it; the built-in is
      named under it rather than dropped. When the condition stops firing
      and the built-in still does, the built-in gets its own row back.

    `atoo watch` does not call this: on the command line the notes
    print at INFO, and `render_event` folds a finding under its host the
    same way, naming it under the host's line."""
    notes = [f for f in findings if isinstance(f, WatchNote)]
    rest = [f for f in findings if not isinstance(f, WatchNote)]
    conditions = [f for f in rest if _is_host(f)]
    alerts: list[Finding] = []
    folded: dict[FindingKey, list[Finding]] = {}
    for f in rest:
        host = None
        if not _is_host(f) and f.addresses:
            cited = set(f.addresses)
            host = next((c for c in conditions if cited <= set(c.addresses)), None)
        if host is None:
            alerts.append(f)
        else:
            folded.setdefault(finding_key(host), []).append(f)
    return PresentedFindings(alerts, notes, folded)


def finding_key(f: Finding) -> FindingKey:
    # (rule_id, addresses, severity) -- addresses is what the rule cited, so
    # the same rule firing for a *different* channel is correctly treated as
    # a different finding, not a repeat of one already known about. The
    # severity is part of it so a finding that is reported at another grade
    # (C004 at INFO while virtual soundcheck is on, a WARNING once it is
    # off) is the old row cleared and a new one, not a quiet recolouring.
    return (f.rule_id, f.addresses, f.severity)


@dataclass
class WatchEvent:
    iteration: int
    at: str
    all_findings: list[Finding]
    new_findings: list[Finding]
    cleared_findings: list[Finding]
    #: A finding still standing whose account changed:
    #: a clip's count or its longest, not the seconds-ago that move every pass.
    updated_findings: list[Finding] = field(default_factory=list)
    #: Why the desk could not be read this pass, or None: the
    #: pass then carries W006 in place of the rules' findings, clears
    #: nothing, and the next pass is compared with the last that reached it.
    unreachable: str | None = None


#: The parts of a clip finding that move every pass on their own: how long
#: ago, and when it clears. What is left is what an update is about.
_CLIP_CLOCK = re.compile(r"(; that was|; the first was| This clears in) .*$")


def _account(finding: Finding) -> str:
    """What a finding says, less the seconds that tick by on their own."""
    return _CLIP_CLOCK.sub("", finding.detail) if finding.rule_id == "L003" else finding.detail


def _default_clock() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def watch(
    state_provider: Callable[[], ConsoleState],
    *,
    rules: list[AuditRule] | None = None,
    interval: float = 2.0,
    max_iterations: int | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], str] = _default_clock,
    session_notes: Callable[[], list[Finding]] | None = None,
) -> Iterator[WatchEvent]:
    """Poll `state_provider()` every `interval` seconds, run `rules`
    (default `audit.DEFAULT_RULES`) against each read, and yield one
    WatchEvent per cycle.

    The first cycle (`iteration == 0`) always has empty `new_findings`/
    `cleared_findings` -- whatever's already wrong when you START
    watching isn't a change, it's the baseline (`all_findings` still
    carries it, for the caller to report once up front). From the second
    cycle on, `new_findings` is exactly what an operator needs an alert
    for: a finding that wasn't there last cycle. `cleared_findings` is
    the mirror -- something that WAS wrong and now isn't.

    A generator, not a thread or a background loop: the caller decides
    how to consume it (print every event, filter to alerts only, stop
    after `max_iterations`). `sleep`/`clock` are injectable so a test (or
    a bounded offline demo cycling through canned states) needs no real
    waiting and no wall-clock dependence.

    `session_notes`, when given, is called every cycle for the notes that
    are about the watch itself and not about the desk (the Virtual
    soundcheck switch, `virtual_soundcheck_note`); a caller whose switch
    changes mid-watch passes a function that reads it.
    """
    previous: dict[FindingKey, Finding] | None = None
    iteration = 0
    while max_iterations is None or iteration < max_iterations:
        try:
            state = state_provider()
        except StopIteration:
            # A finite provider (an offline demo cycling through canned
            # states with no --count given) ends the watch cleanly rather
            # than raising -- PEP 479 would otherwise turn this into a
            # RuntimeError inside a generator, which is not a useful
            # surprise for a caller who just ran out of states to show.
            return
        # A reading that never reached the desk is not a clean
        # desk. It is reported as W006, an ERROR that stands while it lasts,
        # in place of whatever the rules would make of an empty reading.
        unreachable = getattr(state, "unreachable", None)
        # A copy per cycle: a caller may swap the list's contents while
        # this runs (the Watch page's Save does, `WatchSession.replace_rules`),
        # and the next cycle then audits with the new rules.
        findings = ([desk_unreachable_finding(unreachable)] if unreachable else
                    run_audit(state, list(rules) if rules is not None else None))
        noted = False
        if state.name_refresh is not None and state.name_refresh > 1:
            # The same finding every pass, so it is in the baseline and
            # never "new" or "cleared": announced once and kept (the Watch
            # page shows it in its status line, `present_findings`).
            findings.append(name_refresh_note(state.name_refresh))
            noted = True
        if state.clip_status is not None:
            findings.append(clip_status_note(state.clip_status))
            noted = True
        for note in (session_notes() if session_notes is not None else ()):
            findings.append(note)
            noted = True
        if noted:
            findings.sort(key=lambda f: (SEVERITY_ORDER[f.severity], f.rule_id))
        current = {finding_key(f): f for f in findings}

        if previous is None:
            new_findings: list[Finding] = []
            cleared_findings: list[Finding] = []
        else:
            new_findings = [f for key, f in current.items() if key not in previous]
            # Nothing is cleared by a reading of nothing.
            cleared_findings = ([] if unreachable else
                                [f for key, f in previous.items() if key not in current])
        updated_findings = [f for key, f in current.items() if previous is not None
                            and key in previous and f.rule_id == "L003"
                            and _account(f) != _account(previous[key])]

        yield WatchEvent(iteration, clock(), findings, new_findings, cleared_findings,
                         updated_findings, unreachable=unreachable)

        # While the desk is unreachable the last reading that reached it stays
        # the one compared with, W006 joined to it: the pass after the desk
        # answers again says what changed while it was away, and W006 clears.
        previous = ({**previous, **current} if unreachable and previous is not None
                    else current)
        iteration += 1
        if max_iterations is None or iteration < max_iterations:
            sleep(interval)


def render_event(event: WatchEvent) -> str | None:
    """None means "nothing changed this cycle" -- the caller's cue to
    print nothing rather than repeat the same all-clear every interval.
    Not meant for `iteration == 0` (the baseline) -- render that with
    `atoo.audit.render_findings(event.all_findings)` instead."""
    if not event.new_findings and not event.cleared_findings and not event.updated_findings:
        return None
    lines = [f"[{event.at}] change detected:"]
    for verb, findings in (("NEW", event.new_findings), ("UPDATED", event.updated_findings),
                           ("CLEARED", event.cleared_findings)):
        # One fault, one entry, as the Watch page shows it: a
        # finding a host in the same list already says (E003 about the
        # insert CV015 calls bypassed) is named under the host's lines.
        hosts = [f for f in findings if _is_host(f)]
        folded: dict[int, list[Finding]] = {}
        shown = []
        for f in findings:
            host = None if _is_host(f) or not f.addresses else next(
                (h for h in hosts if set(f.addresses) <= set(h.addresses)), None)
            if host is None:
                shown.append(f)
            else:
                folded.setdefault(id(host), []).append(f)
        for group in rule_groups(shown):
            lines += _change_lines(verb, group)
            for f in (x for h in group for x in folded.get(id(h), [])):
                lines.append(f"            with {f.rule_id} {f.title}, about the same: {f.detail}")
    return "\n".join(lines)


def _change_lines(verb: str, group: list[Finding]) -> list[str]:
    """One rule's NEW or CLEARED entry. Several strips that started (or
    stopped) tripping one rule in the same pass are one line, as `audit`
    groups them:

        NEW     [INFO] L002 Active Strip Fader At Floor (2): CH 3 "Vocal", CH 4 "Vocal" -- each is unmuted and in use, but its own fader is at -144dB.

    and where the sentences differ past the strip, one line each under one
    heading."""
    first = group[0]
    head = f"  {verb:<7} [{first.severity.value.upper()}] {first.rule_id} {first.title}"
    if len(group) == 1:
        return [f"{head}: {first.detail}"]
    head += f" ({len(group)})"
    shared = shared_sentence(group)
    if shared is not None:
        items, rest = shared
        return [f"{head}: {', '.join(items)} -- each{rest}"]
    return [f"{head}:"] + [f"            {f.detail}" for f in group]


def name_refresh_note(every: int) -> Finding:
    """W001: the INFO saying names are read at Start and every
    `every` passes, and what that costs."""
    about = (f" (about every {NAME_REFRESH_TARGET_SECONDS}s at the default 2s interval)"
             if every == DEFAULT_NAME_REFRESH else "")
    short = (f"refreshed about every {NAME_REFRESH_TARGET_SECONDS}s"
             if every == DEFAULT_NAME_REFRESH else f"refreshed every {every} readings")
    return watch_note(Diagnostic.audit(
        NAME_REFRESH_RULE_ID, Severity.NOTE, "watch",
        "Names are refreshed, not read every pass",
        f"Strip, bus, DCA, mute-group and input-socket names are read at Start and "
        f"refreshed every {every} readings{about}; a rename shows up at the next refresh. "
        f"Everything else is read every pass. atoo watch --name-refresh 1 reads "
        f"names every pass.",
        (),
    ), "Names", short)


#: The rule id of the INFO saying the Virtual soundcheck switch is on.
VIRTUAL_SOUNDCHECK_RULE_ID = "W003"


def virtual_soundcheck_note() -> Finding:
    """W003: the INFO saying Virtual soundcheck is on, and what that
    changes -- C004 and C005 report at INFO instead of WARNING -- so a quiet
    desk is never mistaken for one with nothing on its alternate inputs.
    Present while the switch is on and absent when it is off."""
    return watch_note(Diagnostic.audit(
        VIRTUAL_SOUNDCHECK_RULE_ID, Severity.NOTE, "watch", "Virtual soundcheck is on",
        "Virtual soundcheck is on: a channel on its alternate input (C004) and the global "
        "alternate switch (C005) are reported at INFO, not as warnings, and every one is still "
        "named. Turn it off when soundcheck ends, and any that is still on its alternate becomes "
        "a warning at once.",
        (),
    ), "Virtual soundcheck", "on, alternate inputs at INFO")


#: The rule id of the INFO saying the show's plan changed on disk after
#: this Watch started.
PLAN_CHANGED_RULE_ID = "W004"


def plan_changed_note() -> Finding:
    """W004: the INFO saying the plan file changed after Start. The plan-bound
    rules (R012 and R013, the plan comparisons) were bound to the plan as it was
    then, so after a rebuild they judge the desk against numbering and routes
    that are no longer the show's."""
    return watch_note(Diagnostic.audit(
        PLAN_CHANGED_RULE_ID, Severity.INFO, "watch", "The plan changed since Watch started",
        "The show's plan changed after this Watch started (a rebuild or an apply), but Watch "
        "is still judging the desk against the plan as it was at Start, so a route or a bus "
        "number the new plan added can be reported wrongly. Stop Watch and start it again "
        "to use the new plan.",
        (),
    ), "Plan", "changed since Start, restart Watch")


def plan_changed_watcher(plan_path) -> "Callable[[], list[Finding]]":
    """A function for `watch(session_notes=...)` that answers `[plan_changed_note()]`
    once the file at `plan_path` no longer holds what it held now, at Start, and
    `[]` until then. The file's size and mtime are looked at every pass; its
    content only when they moved, so a touch that changes nothing is not news."""
    import hashlib
    from pathlib import Path

    path = Path(plan_path)

    def look() -> "tuple[tuple[int, int] | None, str | None]":
        try:
            info = path.stat()
            return (info.st_mtime_ns, info.st_size), hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            return None, None

    seen, digest = look()
    state = {"seen": seen}

    def notes() -> "list[Finding]":
        try:
            info = path.stat()
            now = (info.st_mtime_ns, info.st_size)
        except OSError:
            now = None
        if now == state["seen"]:
            return []
        if now is not None and look()[1] == digest:
            state["seen"] = now
            return []
        return [plan_changed_note()]

    return notes


#: The rule id of the INFO saying this Watch has no plan, or one it could not read.
NO_PLAN_RULE_ID = "W005"
#: The rule id of the ERROR saying the desk could not be read.
DESK_UNREACHABLE_RULE_ID = "W006"
#: The rule id of the WARNING saying the desk on the line is not the one
#: expected.
OTHER_DESK_RULE_ID = "W007"


def other_desk_finding(desk: "dict | None", expected: "list[dict]", source: str,
                       goes_on: str = "Watch goes on, reading and judging the desk on the line",
                       ) -> "Finding | None":
    """W007: the desk that answered is not one `expected` names (by serial,
    or by address for a desk that states none: `journal_stack.same_desk`),
    or None when it is, or nothing was expected.

    A warning, not a refusal: Watch reads and judges the desk
    on the line, which may be right -- a show applied to a backup desk -- but
    a responder elsewhere on the network, or the wrong address typed, would
    otherwise be watched as the show's desk with nothing said. `source` says
    where the expectation came from (`--serial`, the show's journals)."""
    from atoo.journal_stack import describe_desk, same_desk

    if not expected or desk is None:
        return None
    if any(same_desk(desk, other) for other in expected):
        return None
    named = "; ".join(describe_desk(other) for other in expected)
    return Diagnostic.audit(
        OTHER_DESK_RULE_ID, Severity.WARNING, "watch", "Not the desk expected",
        f"The desk on the line is {describe_desk(desk)}, but {source} names {named}. "
        f"{goes_on}; if it is not the one you meant, stop and point it at the right address.",
        (),
    )


def desk_unreachable_finding(reason: str) -> Finding:
    """W006: the desk did not answer this pass, so nothing on it was read.

    Before this a desk that rebooted, or a laptop that dropped off the
    network, read as an empty desk: no findings, every earlier finding
    "cleared", and the page reading ALL OK. A reading of nothing is not
    evidence, so the pass carries this ERROR instead, and clears nothing;
    the findings of the last pass that reached the desk stand until it
    answers again."""
    return Diagnostic.audit(
        DESK_UNREACHABLE_RULE_ID, Severity.ERROR, "watch", "The desk is not answering",
        f"Nothing on the desk was read this pass ({reason}), so this is not a reading of it. "
        "What the last pass that reached it found still stands until it answers again. "
        "Check the desk's power and its network: the cable, the switch, and that this "
        "computer is on the desk's network.",
        (),
    )


def no_plan_note(plan_path=None, reason: str | None = None) -> Finding:
    """W005: the INFO saying Watch is judging the desk without the show's plan,
    and how many checks that costs, counted from the rules that take a plan
    (`audit.rules_needing_a_plan`; the Rules reference names them). Kept to
    two sentences, counts rather than lists: it is read on a terminal and in
    a table row. `plan_path` and `reason` are given when a plan was named but
    could not be read."""
    from atoo.audit import rules_needing_a_plan

    judged, absent = rules_needing_a_plan()
    if plan_path is None:
        title, summary = "Watching without a plan", "no plan, plan checks off"
        lead = "No show's plan was given"
    else:
        title, summary = "The plan could not be read", "plan unreadable, plan checks off"
        lead = f"{plan_path} could not be read ({reason})"
    return watch_note(Diagnostic.audit(
        NO_PLAN_RULE_ID, Severity.INFO, "watch", title,
        f"{lead}, so the {len(absent)} checks that compare the desk with the plan are off, "
        f"{len(judged)} others may warn about something the plan asked for, and a strip "
        f"counts as active only when the desk reads it in use. "
        f"Start Watch with the show: atoo watch --show DIR, or open the show on the Watch page.",
        (),
    ), "Plan", summary)


def plan_notes(plan_path) -> "Callable[[], list[Finding]]":
    """The `watch(session_notes=...)` function for the plan at `plan_path`, the
    one place the command line and the Watch page ask: W005 every pass when
    `plan_path` is None or the file cannot be read, and W004 (`plan_changed_watcher`)
    once it changes after Start. Decided once, at Start."""
    if plan_path is None:
        note = no_plan_note()
        return lambda: [note]
    from atoo.audit import read_plan

    plan, reason = read_plan(plan_path)
    changed = plan_changed_watcher(plan_path)
    if plan is not None:
        return changed
    note = no_plan_note(plan_path, reason)
    return lambda: [note] + changed()


def clip_status_note(status) -> Finding:
    """W002: the INFO saying whether the console's meters are being
    listened to for clips (`metering.ClipMonitor`), and if not,
    why -- the connection could not be had, was lost, or no packets come.
    Keyed on on/off, so the command line says it again when it changes."""
    title = "Clip detection is on" if status.on else "Clip detection is off"
    return watch_note(Diagnostic.audit(
        CLIP_STATUS_RULE_ID, Severity.NOTE, "watch", title, status.detail,
        ("clip:on" if status.on else "clip:off",),
    ), "Clip detection", status.summary)


def _note_rule(rule_id: str, title: str, description: str,
               severity: Severity = Severity.NOTE) -> RuleInfo:
    return RuleInfo(rule_id, severity, "watch", title, description, RUNS_WATCH)


#: Watch's own notes, for the Rules reference (`audit.rule_catalogue` has the
#: rest). Facts about the session, not checks over console state.
WATCH_NOTE_RULES: tuple[RuleInfo, ...] = (
    _note_rule(NAME_REFRESH_RULE_ID, "Names are refreshed, not read every pass",
               "Strip, bus, DCA, mute-group and input-socket names are read at Start and "
               "refreshed every few readings, so a rename shows up at the next refresh. "
               "`atoo watch --name-refresh 1` reads names every pass."),
    _note_rule(CLIP_STATUS_RULE_ID, "Clip detection is on, or off",
               "Whether Watch is listening to the console's meters for clips (L003), and if "
               "not, why: the connection could not be made, was lost, or no meter data arrives."),
    _note_rule(VIRTUAL_SOUNDCHECK_RULE_ID, "Virtual soundcheck is on",
               "While the desk's Virtual soundcheck switch is on, a channel on its alternate "
               "input (C004) and the global alternate switch (C005) are reported at INFO, not as "
               "warnings. Turn it off when soundcheck ends, and any still on its alternate "
               "becomes a warning at once."),
    _note_rule(PLAN_CHANGED_RULE_ID, "The plan changed since Watch started",
               "The show's plan changed after Watch started (a rebuild or an apply), and Watch is "
               "still judging the desk against the plan as it was at Start. Stop Watch and start "
               "it again to use the new plan.", Severity.INFO),
    _note_rule(DESK_UNREACHABLE_RULE_ID, "The desk is not answering",
               "A pass read nothing from the desk: it stopped answering (power, a cable, the "
               "network), or the network refused the requests. The pass reports this in place "
               "of any findings and clears none; the last pass that reached the desk stands "
               "until it answers again, and the pass after that says what changed.",
               Severity.ERROR),
    _note_rule(OTHER_DESK_RULE_ID, "Not the desk expected",
               "The desk that answered states a different serial from the one Watch was told "
               "to expect (`atoo watch --serial`), or is none of the desks the open show's "
               "journals were written to. Watch goes on, reading the desk that answered: a "
               "show applied to a backup desk is a reason; a wrong address, or a device "
               "elsewhere on the network answering for the desk, is another.",
               Severity.WARNING),
    _note_rule(NO_PLAN_RULE_ID, "Watching without a plan",
               "Watch has no plan, or could not read the one it was given, so the checks "
               "listed under Compared with the plan are off, and a few others may warn about "
               "something the plan asked for. Start Watch with the show (`atoo watch --show "
               "DIR`) to judge the desk against it.", Severity.INFO),
)


#: The Watch page's note for a non-default or rejected
#: `ATOO_CONSOLE_WINDOW`.
WINDOW_NOTE_CODE = "console.window"


def window_note(environ=None) -> "WatchNote | None":
    """The Watch page's NOTE saying what `ATOO_CONSOLE_WINDOW`
    did to a live watch's reads, or None when the window is
    the default. Its message is the line `atoo watch` prints for the
    same setting (`console.window_notice`); `atoo watch` does not
    use this -- it prints that line already."""
    from atoo.console import WINDOW_ENV, window_notice, window_setting

    notice = window_notice(environ)
    if notice is None:
        return None
    window, _source, problem = window_setting(environ)
    short = (f"{window}, from {WINDOW_ENV}" if problem is None
             else f"{window} ({WINDOW_ENV} not taken as set)")
    return watch_note(Diagnostic.audit(
        WINDOW_NOTE_CODE, Severity.NOTE, "watch",
        "Reads in flight", notice + ".", (),
    ), "Console window", short)


def refreshing_names(
    read: Callable[[Mapping[str, object] | None], ConsoleState],
    plan: list[tuple[str, str]],
    every: int = DEFAULT_NAME_REFRESH,
) -> Callable[[], ConsoleState]:
    """A state provider that reads names only on the first pass and on
    every `every`-th pass after it.

    `read(names)` is one live read: `audit.read_console_state(console,
    names=names, ...)`. It gets None on a refresh pass -- read every name
    -- and, on the passes between, the names the last refresh read
    (`audit.names_read` over `plan`, the read plan it was made from), so
    those passes do not ask for them and still hand the rules a complete
    state. Each state a pass between refreshes returns says how often
    names are refreshed (`ConsoleState.name_refresh`), which is what puts
    W001 in the findings; so does the first.

    `every <= 1` is today's watch exactly: `read(None)` every pass and
    the state untouched.
    """
    if every <= 1:
        return lambda: read(None)

    passes = 0
    known: dict[str, object] | None = None

    def provider() -> ConsoleState:
        nonlocal passes, known
        refresh = known is None or passes % every == 0
        state = read(None if refresh else known)
        if refresh:
            known = names_read(state, plan)
        else:
            # A socket a strip was patched to since the refresh was read
            # this pass (`read_console_state` asks for any name it was
            # not handed); keep it, so the next pass need not ask again.
            for address, value in names_read(state, []).items():
                known.setdefault(address, value)
        passes += 1
        return replace(state, name_refresh=every)

    return provider
