"""A way back for every writer of plan.json.

A rebuild has always kept the plan it replaces as `plan.previous.json`, one
generation, and said what changed against it. Every other writer of a show's
`plan.json` does the same through `write_plan` -- a Save in Build's step 04,
"Keep this in the show", `atoo presets --expand` over a show's plan, and
Build Changes when it lands: it calls `write_plan` with what it is, and gets
the same way back. Capture writes a new bundle only
(`capture.write_bundle` refuses a directory that exists), so it never
replaces a plan.

**Back out** (`back_out`; step 04's button, `atoo back-out`) puts
`plan.previous.json` back as `plan.json`. One step: the plan it replaces is
not kept, and a second Back out has nothing to restore and says so. It
touches no sheet: a Save changed a sheet and the plan, and backing out
restores the plan only, so it says which sheets now differ from the plan
(the freshness check, which `verify` and the page already read).

A `plan.previous.json` that is not a plan (`{}`, or any JSON with no
`channels`) is never restored: it cannot work, so Back out says
so and leaves `plan.json` as it is. One made in another folder is restored, as
asked, with a WARNING naming that folder: a show's own folder is in its
sheets' records, and a previous plan that names neither this folder nor one
the current plan names was made elsewhere -- a show folder moved or renamed
and then rebuilt, or another show's plan copied in by mistake.

`write_plan` never leaves a show without `plan.json`: it serialises the new
plan first, copies the old one to `plan.previous.json`, then renames the new
one over it (`bundle.atomic_write`), so whatever stops it part way leaves the
old plan or the new one, whole.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from atoo import bundle

#: The sheets a Save writes, by the freshness check's slot.
SHEET_SLOTS = {"input_list": bundle.INPUT_LIST, "bus_sheet": bundle.BUSSES,
               "outputs_sheet": bundle.OUTPUTS, "user_sheet": bundle.USER}


def _load(path: Path) -> "dict | None":
    try:
        plan = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return plan if isinstance(plan, dict) else None


def changes(before: "dict | None", after: "dict | None", title: str) -> list[str]:
    """What `after` changes against `before`, strip by strip, as a rebuild's
    "Changed since the last build" says it -- spillover included (a
    renumbered bus is a moved strip). Empty when there is nothing to compare;
    never raises: it is a report on a plan, not part of writing it."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        return []
    from atoo import plan_diff

    try:
        return plan_diff.compare(before, after).render(against=bundle.PLAN_PREVIOUS, title=title)
    except Exception as exc:  # noqa: BLE001
        return [f"WARNING could not compare {bundle.PLAN} with {bundle.PLAN_PREVIOUS}: {exc}"]


def strips_changed(lines: list[str]) -> bool:
    """Whether `changes` found a strip that differs (its head is not "...:
    nothing -- every strip matches ...")."""
    return bool(lines) and ": nothing -- every strip matches" not in lines[0]


def brief(lines: list[str], limit: int = 4) -> str:
    """`changes`' lines as one sentence for the page: the head and the first
    `limit` strips, the rest counted. The notes on how the strips were
    graded are left to the full listing (`atoo back-out`, a build's log)."""
    if not lines:
        return ""
    items: list[str] = []
    for line in lines[1:]:
        text = " ".join(line.split())
        if line.startswith("  ") and len(line) > 2 and line[2] != " ":
            items.append(text)
        elif items and text and not text.startswith("(`--all-changes`"):
            items[-1] += " " + text
    from atoo.plan_diff import GRADING_NOTE

    grading = " ".join(GRADING_NOTE.split())[:40]
    strips = [i.split(" ", 1)[1] for i in items
              if i.split(" ", 1)[0] in ("INFO", "WARNING") and ": " in i
              and not i.split(" ", 1)[1].startswith(grading)]
    text = lines[0].rstrip(".")
    if strips:
        text += ": " + "; ".join(strips[:limit])
        if len(strips) > limit:
            text += f"; and {len(strips) - limit} more"
    return text + "."


def write_plan(path: "str | Path", plan: dict, *, by: str, ensure_ascii: bool = False) -> list[str]:
    """Write `plan` to `path`. When `path` is a show's `plan.json` that
    exists, the plan it replaces is moved to `plan.previous.json` first (one
    generation: an older one is replaced), and the lines returned say what
    `by` (for example "this Save of busses.csv") changed against it."""
    path = Path(path)
    # Serialised before anything on disk moves, so a plan that cannot be
    # written leaves the show as it was.
    text = json.dumps(plan, indent=2, ensure_ascii=ensure_ascii) + "\n"
    before = None
    if path.name == bundle.PLAN and path.is_file():
        old = path.read_bytes()
        before = _load(path)
        # A copy, then the new plan renamed over the old: plan.json is
        # always there, the old plan or the new one, whatever stops part way.
        bundle.atomic_write(path.with_name(bundle.PLAN_PREVIOUS), old)
    bundle.atomic_write(path, text)
    return changes(before, plan, f"What {by} changed in {bundle.PLAN}")


@dataclass
class BackOut:
    restored: bool
    #: Everything it says, the comparison in full: what `atoo back-out` prints.
    lines: list[str] = field(default_factory=list)
    #: The sheets that now differ from the restored plan, by file name.
    sheets_differ: list[str] = field(default_factory=list)
    #: The comparison alone (`changes`), for `message`.
    changed: list[str] = field(default_factory=list)
    #: The WARNING a restored plan from another folder carries, or None.
    warning: "str | None" = None

    def message(self) -> str:
        """One paragraph for the page: what it did, the comparison in brief,
        and the sheets that now differ."""
        if not self.restored:
            return " ".join(self.lines)
        parts = [self.lines[0], self.warning or "", brief(self.changed)]
        if self.sheets_differ:
            parts.append(self.lines[-1])
        return " ".join(p for p in parts if p)


def back_out(directory: "str | Path", conventions: "Path | None" = None) -> BackOut:
    """Put `plan.previous.json` back as `plan.json`, one step, and say what
    that changed and which sheets now differ from the plan."""
    directory = Path(directory)
    plan_path = directory / bundle.PLAN
    previous_path = directory / bundle.PLAN_PREVIOUS
    if not previous_path.is_file():
        return BackOut(False, [
            f"Nothing to back out: there is no {bundle.PLAN_PREVIOUS}. Back out goes one step "
            "back, to the plan the last Save, Keep or build replaced, and that step has been "
            "taken or there was none."])
    previous = _load(previous_path)
    if previous is None or not isinstance(previous.get("channels"), list):
        # `{}`, or any JSON object that is not a plan.
        return BackOut(False, [
            f"Nothing was backed out: {bundle.PLAN_PREVIOUS} does not load as a plan, so "
            f"{bundle.PLAN} was left as it is."])
    current = _load(plan_path) if plan_path.is_file() else None
    # Restored all the same, and said: a show folder moved or renamed and
    # then rebuilt records only its new folder, and Back out is asked for.
    foreign = _made_elsewhere(previous, current, directory)
    warning = (f"WARNING: {bundle.PLAN_PREVIOUS} was made in {foreign}, not this show's folder; "
               "restored all the same." if foreign else None)
    os.replace(previous_path, plan_path)
    lines = [f"Backed out: {bundle.PLAN} is the plan the last change replaced, from "
             f"{bundle.PLAN_PREVIOUS}. That was one step; there is nothing further to back "
             "out to."]
    if warning:
        lines.append(warning)
    changed = changes(current, previous, f"What backing out changed in {bundle.PLAN}")
    lines += changed
    sheets_differ = _sheets_that_differ(previous, directory, conventions)
    if sheets_differ:
        lines.append(f"The sheets were not changed: {_and(sheets_differ)} now "
                     f"{'differs' if len(sheets_differ) == 1 else 'differ'} from {bundle.PLAN}. "
                     "Save the sheet again, or rebuild, to bring the plan to it.")
    return BackOut(True, lines, sheets_differ, changed, warning)


def _recorded_folders(plan: "dict | None") -> dict:
    """The folders `plan` says it was made in, each as it is compared and as
    it is shown: each sheet record's absolute path less its path in the
    bundle. Empty when it records none (an older plan, or a sheet outside the
    bundle)."""
    meta = plan.get("meta") if isinstance(plan, dict) else None
    if not isinstance(meta, dict):
        return {}
    folders = {}
    for slot in SHEET_SLOTS:
        record = meta.get(slot)
        if not isinstance(record, dict):
            continue
        absolute, relative = record.get("absolute_path"), record.get("bundle_relative_path")
        if not (isinstance(absolute, str) and isinstance(relative, str)):
            continue
        parts = Path(relative).parts
        if not parts or ".." in parts:
            continue
        folder = Path(absolute)
        for _ in parts:
            folder = folder.parent
        folders[os.path.normcase(os.path.normpath(str(folder)))] = str(folder)
        # The same folder reached through a link (/tmp and /private/tmp).
        folders[os.path.normcase(os.path.realpath(folder))] = str(folder)
    return folders


def _made_elsewhere(previous: dict, current: "dict | None", directory: Path) -> "str | None":
    """The folder `previous` was made in when it is not this show's: neither
    this folder nor one the current plan records (a copied bundle keeps its
    old folder in the records it did not rewrite), for Back out's WARNING.
    None when the plan does not say, or says this show."""
    theirs = _recorded_folders(previous)
    if not theirs:
        return None
    ours = set(_recorded_folders(current)) | {
        os.path.normcase(os.path.abspath(directory)),
        os.path.normcase(os.path.realpath(directory))}
    if set(theirs) & ours:
        return None
    return sorted(theirs.values())[0]


def _sheets_that_differ(plan: dict, directory: Path, conventions) -> list[str]:
    from atoo import plan_freshness

    try:
        show = bundle.Bundle(directory)
        assessment = plan_freshness.assess_bundle(plan, show, conventions)
    except Exception:  # noqa: BLE001 -- a report, never a failure of the back-out
        return []
    return [SHEET_SLOTS[r["slot"]] for r in assessment.get("reasons") or []
            if r.get("slot") in SHEET_SLOTS]


def _and(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
