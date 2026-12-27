"""Save: a sheet's edit written to its file and laid onto `plan.json`, with no
model (the mid-service compile of use case B).

A Save takes one of a show's four sheets -- `input.csv`, `busses.csv`,
`outputs.csv`, `user.csv` -- as the engineer edited it, and:

1. refuses, naming the cell, anything that cannot physically work on the
   desk (`sheets.refuse_new_errors`, and each sheet's own overlay), before
   anything is written;
2. writes the sheet, touching only the rows that changed;
3. lays it onto `plan.json` (`sheets.overlay_inputs` / `overlay_busses`,
   `outputs_sheet.overlay`, `user_sheet.overlay`), keeping the plan it
   replaces as `plan.previous.json` (`plan_history.write_plan`), recording
   the sheet's fingerprint, its INFO lines among the plan's notes, and what
   it leaves for Apply (`meta.sheet_pending`, which Watch's CV023 reads);
4. brings the other sheets along where they restate what changed (a moved
   bus output follows into `outputs.csv` and back; a renamed channel or bus
   is renamed in the bus sheet's `sources`).

The page's Save (step 04 of Build) and `atoo save` both come here; the page
adds only what a web request needs (the local-only and stale-page guards,
the save lock and the page's payload). Build Changes is to
reuse the same bookkeeping.

Every function takes the show and the plan as it stands, and returns a
`SaveResult`; a file that cannot be read or written, or a page row that no
longer fits the file, is a `SaveError`.
"""

from __future__ import annotations

import copy
import difflib
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from atoo import bundle, conventions_ref, made_from, plan_freshness, plan_history, source_edit
from atoo import sheets as sheets_module

INPUT_LIST = "input_list"
BUS_SHEET = "bus_sheet"
OUTPUTS_SHEET = "outputs_sheet"
USER_SHEET = "user_sheet"
#: Each sheet's file in a show bundle.
FILES = {INPUT_LIST: bundle.INPUT_LIST, BUS_SHEET: bundle.BUSSES,
         OUTPUTS_SHEET: bundle.OUTPUTS, USER_SHEET: bundle.USER}

NO_PLAN = "There is no plan.json to update yet: the next build makes one."

#: Called after `plan.json` is written: `(plan, sheet file name, saved at)`.
PlanWritten = Callable[[dict, str, str], None]


class SaveError(Exception):
    """A Save that could not be carried out: a file that cannot be read or
    written, or (``stale``) rows that no longer fit the file on disk."""

    def __init__(self, message: str, *, slot: str, stale: bool = False,
                 conflict: bool = False) -> None:
        super().__init__(message)
        self.slot = slot
        self.stale = stale
        #: The file on disk is in a state the Save cannot splice into (a
        #: cell `csv` cannot read): a conflict with the file, not a bad request.
        self.conflict = conflict or stale


@dataclass
class SaveResult:
    """What one Save did. `refusals` non-empty means nothing was written."""

    slot: str
    path: Path
    label: str
    wrote: bool = False
    message: str = ""
    plan_written: bool = False
    refusals: list = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    changes: list[str] = field(default_factory=list)
    #: The input list's and bus sheet's row account (`source_edit`).
    summary: "dict | None" = None

    @property
    def refused(self) -> bool:
        return bool(self.refusals)

    def refusal_text(self) -> str:
        texts = [r.text() for r in self.refusals]
        what = self.label if self.slot == INPUT_LIST else FILES[self.slot]
        return (f"Nothing was saved: {len(texts)} cell(s) of {what} cannot work on the "
                "desk -- " + "; ".join(texts[:4]) + ("; ..." if len(texts) > 4 else ""))


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------

def raw_text(path: "Path | None") -> "str | None":
    """A file's text exactly as its bytes say -- no newline translation,
    unlike `Path.read_text`, which reads ``\\r\\n`` as ``\\n``. What a Save
    splices into, so a CRLF file stays CRLF. None when unreadable."""
    if path is None:
        return None
    try:
        return path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _write(path: Path, text: str, slot: str) -> None:
    try:
        # Whole or not at all, and as UTF-8 bytes: text mode
        # would translate "\n" to the platform's line ending and undo the
        # splice's care.
        bundle.atomic_write(path, text)
    except OSError as exc:
        raise SaveError(f"couldn't write {path}: {exc.strerror}", slot=slot) from None


def label(show, slot: str) -> str:
    """The sheet as a message names it: `touringband/busses.csv`."""
    return f"{show.directory.name}/{FILES[slot]}"


def input_list_record(path: Path, bundle_dir) -> dict:
    """`meta.input_list` for the input list at `path`: its fingerprint, and
    its text, which the next `atoo save` diffs an edit against (the page
    sends its rows' old line numbers; a file edited elsewhere has none)."""
    record = plan_freshness.input_list_record(path, bundle_dir)
    text = raw_text(Path(path))
    if text is not None:
        record["text"] = text
    return record


# ---------------------------------------------------------------------------
# The plan with a sheet laid on, not yet written
# ---------------------------------------------------------------------------

def sheets_update(show, plan: "dict | None", *, input_change=None, bus_change=None) -> "dict | None":
    """The plan with a sheet's edit laid on, not yet written: `input_change`
    is `(text before, text after, lines)`, `bus_change` `(rows before, rows
    after)`. None when the bundle has no plan to update."""
    from atoo import verify_plan

    if plan is None:
        return None
    result = sheets_module.Result(plan=copy.deepcopy(plan))
    input_text = raw_text(show.path(bundle.INPUT_LIST)) or ""
    cells: dict = {}
    if input_change is not None:
        before, after, lines = input_change
        sheets_module.overlay_inputs(plan, before, after, lines, result=result)
        input_text = after
        cells = sheets_module.input_cells(before, after, lines, result.plan)
    if bus_change is not None:
        before_rows, after_rows = bus_change
        sheets_module.overlay_busses(
            result.plan, after_rows, before=before_rows, result=result,
            categories=sheets_module.categories_by_channel(result.plan, input_text))
        cells = sheets_module.bus_cells(before_rows or [], after_rows, result.plan)
    if not result.refusals:
        sheets_module.refuse_new_errors(
            plan, result, console_model=verify_plan.resolve_console_model(plan))
    return {"before": plan, "result": result, "cells": cells}


def outputs_sheet_update(plan: "dict | None", rows: list[dict]) -> "dict | None":
    from atoo import outputs_sheet, verify_plan

    if plan is None:
        return None
    result = outputs_sheet.overlay(plan, rows, complete=True,
                                   console_model=verify_plan.resolve_console_model(plan))
    return {"before": plan, "result": result, "cells": {}}


def user_sheet_update(plan: "dict | None", rows: list[dict]) -> "dict | None":
    from atoo import user_sheet, verify_plan

    if plan is None:
        return None
    result = user_sheet.overlay(plan, rows, complete=True,
                                console_model=verify_plan.resolve_console_model(plan))
    return {"before": plan, "result": result, "cells": {}}


# ---------------------------------------------------------------------------
# The other sheets, brought along
# ---------------------------------------------------------------------------

def bus_sheet_records(show) -> list[dict]:
    """`busses.csv`'s records as `{"line", "values"}`, or none."""
    path = show.directory / bundle.BUSSES
    text = raw_text(path) if path.is_file() else None
    if text is None:
        return []
    _header, records, _end = source_edit.read_records(text)
    return [{"line": i, "values": r.values} for i, r in enumerate(records)]


def outputs_follow(show, update: dict) -> list[str]:
    """A bus-sheet Save that moved a bus's, Main's or Matrix's
    outputs brings `outputs.csv` along (`outputs_sheet.follow_plan`), so
    the two files agree and the next build does not lay the old row back
    on, which would make the move a copy. A captured show's sheet is the
    whole list, so a newly patched socket gains its row. The sheet's
    fingerprint in the plan moves with it when the plan was current with
    it. Before the plan is written: it carries that fingerprint."""
    from atoo import outputs_sheet

    path = show.directory / bundle.OUTPUTS
    if not path.is_file():
        return []
    original = raw_text(path)
    after = update["result"].plan
    captured = made_from.is_captured(after)
    try:
        text, said = outputs_sheet.follow_plan(original, update["before"], after,
                                               complete=captured)
    except source_edit.EditError as exc:
        return [f"{bundle.OUTPUTS} could not be brought up to date ({str(exc).rstrip('.')}); "
                "fix that line, then edit its rows to match busses.csv."]
    if not said or text is None or text == original:
        return []
    old_sha = conventions_ref.file_sha256(path)
    try:
        _write(path, text, OUTPUTS_SHEET)
    except SaveError:
        return [f"{bundle.OUTPUTS} could not be brought up to date; edit its rows for "
                f"{', '.join(said[:4])} to match."]
    meta = after.setdefault("meta", {})
    recorded = meta.get("outputs_sheet")
    if isinstance(recorded, dict) and recorded.get("sha256") == old_sha:
        meta["outputs_sheet"] = plan_freshness.input_list_record(path, show.directory)
    return [f"{bundle.OUTPUTS} follows: {'; '.join(said[:6])}"
            + (f"; and {len(said) - 6} more" if len(said) > 6 else "") + "."]


def busses_follow(show, update: dict) -> list[str]:
    """An Outputs Save that moved a bus's, Main's or Matrix's sockets brings
    `busses.csv`'s Outputs cell for it along, so the two files agree: the
    cell follows outputs.csv. A blank cell stays blank (it
    means "the plan's"); the plan's bus-sheet fingerprint moves with the
    file when the plan was current with it."""
    from atoo import outputs_sheet

    path = show.directory / bundle.BUSSES
    if not path.is_file():
        return []
    after = update["result"].plan
    moved = {f"{ {'BUS': 'Bus', 'MAIN': 'Main', 'MTX': 'Matrix'}[src[0]] } {(src[1] + 1) // 2}"
             for socket in outputs_sheet.changed_sockets(update["before"], after)
             for src in (outputs_sheet.output_sources(update["before"]).get(socket),
                         outputs_sheet.output_sources(after).get(socket))
             if src is not None and src[0] in ("BUS", "MAIN", "MTX")}
    if not moved:
        return []
    now = {d["bus"]: d.get("outputs") or "" for d in sheets_module.bus_rows_from_plan(after)}
    original = raw_text(path)
    rows, said = [], []
    for record in bus_sheet_records(show):
        values = dict(record["values"])
        parsed = sheets_module.parse_label(values.get("bus"))
        row_label = (sheets_module.label_of(*parsed) if parsed and parsed[1] is not None
                     else None)
        if (row_label in moved and (values.get("outputs") or "").strip()
                and values["outputs"].strip() != now.get(row_label, "")):
            values["outputs"] = now.get(row_label, "")
            said.append(f"{row_label} {values['outputs'] or 'none'}")
        rows.append({"line": record["line"], "values": values})
    if not said:
        return []
    old_sha = conventions_ref.file_sha256(path)
    try:
        text, _summary = source_edit.splice_bus_sheet(original, rows)
        _write(path, text, BUS_SHEET)
    except (source_edit.EditError, SaveError):
        return [f"{bundle.BUSSES} could not be brought up to date; its Outputs cells for "
                f"{', '.join(said[:4])} still say the old sockets."]
    meta = after.setdefault("meta", {})
    recorded = meta.get("bus_sheet")
    if isinstance(recorded, dict) and recorded.get("sha256") == old_sha:
        meta["bus_sheet"] = plan_freshness.input_list_record(path, show.directory)
    return [f"{bundle.BUSSES}'s Outputs column follows: {'; '.join(said[:6])}"
            + (f"; and {len(said) - 6} more" if len(said) > 6 else "") + "."]


def rename_sources_in_sheet(show, spelling: dict, dropped: "set | None" = None) -> bool:
    """The bus sheet's `sources` cells, with renamed channels and buses
    written by their new names, and the objects a row took OFF no longer
    named. True when busses.csv changed."""
    path = show.directory / bundle.BUSSES
    text = raw_text(path) if path.is_file() else None
    if not text or not (spelling or dropped):
        return False
    _header, records, _end = source_edit.read_records(text)
    rows = []
    for i, record in enumerate(records):
        cell = record.values.get("sources") or ""
        new = sheets_module.drop_from_sources(
            sheets_module.rename_in_sources(cell, spelling), dropped or set())
        rows.append({"line": i, "values": {"sources": new} if new != cell else {}})
    new_text, _summary = source_edit.splice_bus_sheet(text, rows)
    if new_text == text:
        return False
    bundle.atomic_write(path, new_text)
    return True


# ---------------------------------------------------------------------------
# Writing the plan
# ---------------------------------------------------------------------------

def said_without_change(result) -> list[str]:
    if result.uncarried:
        return ["The plan has no field for " + ", ".join(result.uncarried[:4])
                + (" and more" if len(result.uncarried) > 4 else "")
                + ", so it reads Stale until it is rebuilt."]
    return []


def write_plan_update(show, update: dict, *, sheet_path: Path, before_sha, slot: str,
                      on_written: "PlanWritten | None" = None) -> list[str]:
    """Write the updated plan.json, with the sheet's new fingerprint when
    the plan was current with the sheet before this Save, and the Save's
    INFO lines among its notes. Returns what to say about it; `on_written`
    hears of the plan written (the page's running Watch follows it)."""
    result = update["result"]
    plan = result.plan
    meta = plan.setdefault("meta", {})
    key = slot if slot in (INPUT_LIST, USER_SHEET, OUTPUTS_SHEET) else BUS_SHEET
    recorded = meta.get(key) if isinstance(meta.get(key), dict) else None
    # The bus sheet and the user sheet are laid on whole (every filled
    # cell), so after a Save the plan says what the sheet says, whatever
    # it said before. The input list is laid on by the rows that changed,
    # so its record moves only when the plan agreed with it before.
    was_current = key in (BUS_SHEET, USER_SHEET, OUTPUTS_SHEET)
    if recorded and recorded.get("sha256") == before_sha:
        was_current = True
    # A captured plan was made from no conventions, so no rebuild reads
    # a category, a note or a preset into it: those never make it stale.
    captured = meta.get("made_from") in made_from.CAPTURED_FROM
    if captured:
        result.uncarried = []
    if was_current and not result.unplaced and not result.uncarried:
        meta[key] = (input_list_record(sheet_path, show.directory) if key == INPUT_LIST
                     else plan_freshness.input_list_record(sheet_path, show.directory))
    # The rows this Save edited are saved, not built, until Build Changes
    # works them: which cells changed, added to any earlier.
    for collection, key, sheet, row, cells in result.edited:
        edits = meta.setdefault("sheet_edits", {})
        entry = edits.setdefault(f"{collection}:{key}", {"sheet": sheet, "row": row, "cells": []})
        entry["row"] = row
        entry["cells"] = list(dict.fromkeys([*entry.get("cells", []), *cells]))
    notes = plan.setdefault("notes", [])
    texts = {n.get("text") for n in notes if isinstance(n, dict)}
    for text in result.notes:
        if text not in texts:
            notes.append({"text": text, "source": "sheets"})
    if plan == update["before"]:
        return said_without_change(result)
    # What the edit leaves for Apply, kept until the desk has it: Watch's
    # CV023 ("Sheet differs from desk") reads it.
    try:
        pending = sheets_module.pending_writes(
            update["before"], plan, update.get("cells") or {},
            (update["before"].get("meta") or {}).get("sheet_pending"))
    except Exception:  # noqa: BLE001 -- a plan Apply cannot target says nothing
        pending = (update["before"].get("meta") or {}).get("sheet_pending") or []
    if pending:
        meta["sheet_pending"] = pending
    meta["sheets_saved_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    # The plan this Save replaces is kept as plan.previous.json, and Back
    # out puts it back.
    sheet_name = FILES.get(slot, bundle.INPUT_LIST)
    changed = plan_history.write_plan(show.plan, plan, by=f"this Save of {sheet_name}")
    if on_written is not None:
        on_written(plan, sheet_name, meta["sheets_saved_at"])
    said = []
    if result.changes:
        said.append(f"The plan is updated: {'; '.join(result.changes[:6])}"
                    + (f"; and {len(result.changes) - 6} more" if len(result.changes) > 6
                       else "") + ".")
    if plan_history.strips_changed(changed):
        # What the Save changed strip by strip, spillover included, and
        # the way back.
        said.append(plan_history.brief(changed))
        said.append(f"Back out puts the plan from before this Save back "
                    f"({bundle.PLAN_PREVIOUS}).")
    if result.uncarried:
        said.append("The plan has no field for " + ", ".join(result.uncarried[:4])
                    + (" and more" if len(result.uncarried) > 4 else "")
                    + ", so it reads Stale until it is rebuilt.")
    if result.unplaced:
        said.append(f"{', '.join(repr(n) for n in result.unplaced)} "
                    f"{'has' if len(result.unplaced) == 1 else 'have'} no channel cell, so "
                    "the plan has no channel for it yet: fill its channel cell, or rebuild.")
    return said


# ---------------------------------------------------------------------------
# The four Saves
# ---------------------------------------------------------------------------

def _rows_account(summary: dict, *, removed: bool = True, columns: bool = True) -> str:
    parts = []
    if summary.get("changed"):
        parts.append(f"{len(summary['changed'])} row(s) changed")
    if summary.get("added"):
        parts.append(f"{summary['added']} added")
    if removed and summary.get("removed"):
        parts.append(f"{summary['removed']} removed")
    if columns and summary.get("columns_added"):
        parts.append("column(s) added: " + ", ".join(summary["columns_added"]))
    return ", ".join(parts)


def save_input_list(show, plan: "dict | None", rows: "list[dict] | None" = None, *,
                    record_count: "int | None" = None,
                    on_written: "PlanWritten | None" = None) -> SaveResult:
    """Save `input.csv`. `rows` is the page's table (`source_edit.
    splice_input_list`); None lays on the file as it stands, against the
    text the plan last took in (`meta.input_list.text`)."""
    path = show.path(bundle.INPUT_LIST)
    shown = label(show, INPUT_LIST)
    original = raw_text(path)
    if original is None:
        raise SaveError(f"couldn't read {path} as UTF-8 text", slot=INPUT_LIST)
    if rows is not None:
        try:
            text, summary = source_edit.splice_input_list(original, rows,
                                                          record_count=record_count)
        except source_edit.EditError as exc:
            raise SaveError(f"{exc}. Nothing was saved.", slot=INPUT_LIST, stale=True) from None
        before, lines = original, [row.get("line") for row in rows]
    else:
        text, summary = original, {"changed": [], "added": 0, "removed": 0, "columns_added": []}
        before = _input_text_taken_in(plan)
        recorded = ((plan or {}).get("meta") or {}).get(INPUT_LIST)
        if before is None and isinstance(recorded, dict) \
                and recorded.get("sha256") == conventions_ref.file_sha256(path):
            before = text   # the plan took in this very file: nothing to lay on
        lines = _lines_between(before, text) if before is not None else None
    result = SaveResult(slot=INPUT_LIST, path=path, label=shown, summary=summary)
    if rows is not None and text == original:
        result.message = f"Nothing to save -- {shown} already says that. The file was not touched."
        return result
    if rows is None and plan is None:
        result.message = NO_PLAN
        return result
    if rows is None and (before is None or before == text):
        result.message = (f"Nothing to lay on -- {shown} is as the plan last took it in."
                          if before == text else _no_text_taken_in(shown))
        return result
    # The edit is laid onto the plan too, with no model, and a
    # cell that cannot work on the desk is refused before anything is written.
    update = sheets_update(show, plan, input_change=(before, text, lines))
    if update is not None and update["result"].refusals:
        result.refusals = update["result"].refusals
        result.message = result.refusal_text()
        return result
    sha_before = conventions_ref.file_sha256(path)
    if rows is not None:
        _write(path, text, INPUT_LIST)
        result.wrote = True
    plan_said: list[str] = []
    if update is not None:
        bus_path = show.directory / bundle.BUSSES
        bus_sha = conventions_ref.file_sha256(bus_path)
        if rename_sources_in_sheet(show, update["result"].sources_spelling()):
            plan_said.append(f"Renamed inputs are written by their new names in "
                             f"{bundle.BUSSES}'s sources.")
            meta = update["result"].plan.setdefault("meta", {})
            recorded = meta.get("bus_sheet")
            if isinstance(recorded, dict) and recorded.get("sha256") == bus_sha:
                meta["bus_sheet"] = plan_freshness.input_list_record(bus_path, show.directory)
        if rows is None:
            # Laid on from the file as it stands: the plan now agrees with it.
            sha_before = (update["before"].get("meta") or {}).get(INPUT_LIST, {}).get("sha256")
        plan_said += write_plan_update(show, update, sheet_path=path, before_sha=sha_before,
                                       slot=INPUT_LIST, on_written=on_written)
        result.notes = update["result"].notes
        result.changes = update["result"].changes
    result.plan_written = bool(plan_said)
    account = _rows_account(summary) or ("rows reordered" if rows is not None else "")
    head = f"Saved {shown}: {account}." if rows is not None else f"Laid {shown} on."
    result.message = head + "".join(" " + line for line in plan_said)
    return result


def _input_text_taken_in(plan: "dict | None") -> "str | None":
    record = ((plan or {}).get("meta") or {}).get(INPUT_LIST)
    text = record.get("text") if isinstance(record, dict) else None
    return text if isinstance(text, str) else None


def _no_text_taken_in(shown: str) -> str:
    return (f"{shown} was not laid on: this plan was made before Atoo kept the input list it "
            "took in, so there is nothing to tell what changed against. Save it once in Build's "
            "step 04, or rebuild; every Save and build from now on keeps it.")


def _lines_between(before: str, after: str) -> list["int | None"]:
    """Which row of `before` each row of `after` was, as the page's Save
    sends it: equal rows matched in order, a changed run paired row for
    row, and a row with no partner new (None)."""
    old = [tuple(sorted(r.values.items())) for r in source_edit.read_records(before)[1]]
    new = [tuple(sorted(r.values.items())) for r in source_edit.read_records(after)[1]]
    lines: list["int | None"] = [None] * len(new)
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=old, b=new, autojunk=False).get_opcodes():
        if tag in ("equal", "replace"):
            for offset in range(min(i2 - i1, j2 - j1)):
                lines[j1 + offset] = i1 + offset
    return lines


def save_bus_sheet(show, plan: "dict | None", rows: "list[dict] | None" = None, *,
                   record_count: "int | None" = None,
                   on_written: "PlanWritten | None" = None) -> SaveResult:
    """Save `busses.csv`. `rows` is the page's table; None lays on the file as
    it stands, whole, as a build does."""
    path = show.directory / bundle.BUSSES
    shown = label(show, BUS_SHEET)
    original = raw_text(path) if path.is_file() else None
    if rows is None and original is None:
        raise SaveError(f"there is no {bundle.BUSSES} in this show to lay on", slot=BUS_SHEET)
    sha_now = conventions_ref.file_sha256(path) if original is not None else None
    if rows is not None:
        try:
            text, summary = source_edit.splice_bus_sheet(original, rows,
                                                         record_count=record_count)
        except source_edit.EditError as exc:
            raise SaveError(f"{exc}. Nothing was saved.", slot=BUS_SHEET, stale=True) from None
        before_rows = [r.values for r in source_edit.read_records(original or "")[1]]
    else:
        text, summary = original, {"changed": [], "added": 0}
        before_rows = None
    after_rows = [r.values for r in source_edit.read_records(text)[1]]
    result = SaveResult(slot=BUS_SHEET, path=path, label=shown, summary=summary)
    update = sheets_update(show, plan, bus_change=(before_rows, after_rows))
    if update is not None and update["result"].refusals:
        result.refusals = update["result"].refusals
        result.message = result.refusal_text()
        return result
    result.wrote = text != original
    if result.wrote:
        _write(path, text, BUS_SHEET)
    said: list[str] = []
    if update is not None:
        spelling, dropped = update["result"].sources_spelling(), update["result"].dropped
        if rename_sources_in_sheet(show, spelling, dropped):
            said.append(" ".join(
                (["Renamed sources are written by their new names in it."] if spelling else [])
                + (["What it takes out (OFF) is out of its other rows' sources."]
                   if dropped else [])))
        said += outputs_follow(show, update)
        said += write_plan_update(show, update, sheet_path=path, before_sha=sha_now,
                                  slot=BUS_SHEET, on_written=on_written)
        result.notes = update["result"].notes
        result.changes = update["result"].changes
    else:
        said.append(NO_PLAN)
    result.plan_written = any(s.startswith("The plan is updated") for s in said)
    if not result.wrote and not said:
        result.message = f"Nothing to save -- {shown} already says that, and the plan agrees."
    else:
        account = _rows_account(summary, removed=False, columns=False)
        head = (f"Saved {shown}" + (f": {account}" if account else "") + ". "
                if result.wrote else "")
        result.message = (head + " ".join(said)).strip()
    return result


def outputs_rows_written(rows: list[dict], plan: "dict | None") -> list[dict]:
    """`outputs.csv` as a Save writes it: one row per socket the plan now
    patches (a run typed as one row is written a row per socket), in the
    desk's output order and words, each with the notes its row was given,
    and one for each socket a row took OFF (its Remove row button), which
    stays, so a rebuild leaves the socket disconnected over the conventions;
    then a row for each monitor the plan sets. With no plan to
    say it, the rows as typed."""
    from atoo import outputs_sheet

    if plan is None:
        return rows
    notes, off = {}, set()
    for _line, row in outputs_sheet.expand_rows(rows)[0]:
        socket = outputs_sheet.parse_output(row.get("output"))
        if socket is not None and row.get("notes"):
            notes[socket] = row["notes"]
        if socket is not None and (row.get("source") or "").strip().upper() == outputs_sheet.OFF:
            off.add(socket)
    found = outputs_sheet.output_sources(plan)
    # A monitor row is written as the plan now has it, with the
    # notes it was given; a blank one has left the plan, and the sheet.
    for _line, row in outputs_sheet.expand_rows(rows)[0]:
        monitor = outputs_sheet.parse_monitor(row.get("output"))
        if monitor is not None and row.get("notes"):
            notes[outputs_sheet.monitor_label(monitor)] = row["notes"]
    return [{"output": outputs_sheet.format_output(*socket),
             "source": (outputs_sheet.source_words(*found[socket]) if socket in found
                        else outputs_sheet.OFF),
             "notes": notes.get(socket, "")}
            for socket in sorted(set(found) | off, key=lambda key: outputs_sheet.socket_order(*key))
            ] + [dict(row, notes=notes.get(row["output"], ""))
                 for row in outputs_sheet.monitor_rows(plan)]


def _sheet_rows(text: str, columns) -> list[dict]:
    """A whole sheet's rows, as the page sends them, from its file."""
    _header, records, _end = source_edit.read_records(text)
    rows = [{c: str(r.values.get(c) or "").strip() for c in columns} for r in records]
    return [r for r in rows if any(r.values())]


def save_outputs_sheet(show, plan: "dict | None", rows: "list[dict] | None" = None, *,
                       on_written: "PlanWritten | None" = None) -> SaveResult:
    """Save `outputs.csv`: `rows` is the page's table, or None for the file as
    it stands. Laid on whole; the file is written as the plan now patches."""
    from atoo import outputs_sheet, sheet_csv

    path = show.directory / bundle.OUTPUTS
    shown = label(show, OUTPUTS_SHEET)
    original = raw_text(path) if path.is_file() else None
    sha_now = conventions_ref.file_sha256(path) if original is not None else None
    if rows is None and original is None:
        raise SaveError(f"there is no {bundle.OUTPUTS} in this show to lay on",
                        slot=OUTPUTS_SHEET)
    # A cell `csv` cannot read is refused, naming its line, before the rows
    # replace the file.
    problem = sheet_csv.check(original or "", bundle.OUTPUTS)
    if problem:
        raise SaveError(f"{problem} Nothing was saved.", slot=OUTPUTS_SHEET, conflict=True)
    if rows is None:
        rows = _sheet_rows(original, outputs_sheet.COLUMNS)
    rows = [{c: str(r.get(c) or "").strip() for c in outputs_sheet.COLUMNS} for r in rows]
    rows = [r for r in rows if r["output"] or r["source"]]
    result = SaveResult(slot=OUTPUTS_SHEET, path=path, label=shown)
    update = outputs_sheet_update(plan, rows)
    if update is not None and update["result"].refusals:
        result.refusals = update["result"].refusals
        result.message = result.refusal_text()
        return result
    # The file says what the plan now patches, socket by socket, in the
    # desk's words (`usb 5` is written `USB 5`), with each row's notes;
    # a socket a row took OFF keeps its OFF row.
    text = outputs_sheet.csv_text(outputs_rows_written(
        rows, update["result"].plan if update is not None else None))
    result.wrote = text != original
    if result.wrote:
        _write(path, text, OUTPUTS_SHEET)
    said: list[str] = []
    if update is not None:
        said += busses_follow(show, update)
        said = write_plan_update(show, update, sheet_path=path, before_sha=sha_now,
                                 slot=OUTPUTS_SHEET, on_written=on_written) + said
        result.notes = update["result"].notes
        result.changes = update["result"].changes
    else:
        said.append(NO_PLAN)
    _finish_whole(result, said)
    return result


def save_user_sheet(show, plan: "dict | None", rows: "list[dict] | None" = None, *,
                    on_written: "PlanWritten | None" = None) -> SaveResult:
    """Save `user.csv`: `rows` is the page's table, or None for the file as it
    stands. Laid on whole; the file is written as the plan now holds it."""
    from atoo import sheet_csv, user_sheet

    path = show.directory / bundle.USER
    shown = label(show, USER_SHEET)
    original = raw_text(path) if path.is_file() else None
    sha_now = conventions_ref.file_sha256(path) if original is not None else None
    if rows is None and original is None:
        raise SaveError(f"there is no {bundle.USER} in this show to lay on", slot=USER_SHEET)
    problem = sheet_csv.check(original or "", bundle.USER)
    if problem:
        raise SaveError(f"{problem} Nothing was saved.", slot=USER_SHEET, conflict=True)
    if rows is None:
        rows = _sheet_rows(original, user_sheet.COLUMNS)
    rows = [{c: str(r.get(c) or "").strip() for c in user_sheet.COLUMNS} for r in rows]
    rows = [r for r in rows if any(r.values())]
    result = SaveResult(slot=USER_SHEET, path=path, label=shown)
    update = user_sheet_update(plan, rows)
    if update is not None and update["result"].refusals:
        result.refusals = update["result"].refusals
        result.message = result.refusal_text()
        return result
    # The file says what the plan now holds, slot by slot, in the desk's
    # words, so a Save also tidies what was typed ("ch 19"); a slot a row
    # took OFF keeps its OFF row, so a rebuild leaves it out.
    text = user_sheet.csv_text(user_sheet.rows_written(rows, update["result"].plan)
                               if update is not None else rows)
    result.wrote = text != original
    if result.wrote:
        _write(path, text, USER_SHEET)
    if update is not None:
        said = write_plan_update(show, update, sheet_path=path, before_sha=sha_now,
                                 slot=USER_SHEET, on_written=on_written)
        result.notes = update["result"].notes
        result.changes = update["result"].changes
    else:
        said = [NO_PLAN]
    _finish_whole(result, said)
    return result


def _finish_whole(result: SaveResult, said: list[str]) -> None:
    result.plan_written = any(s.startswith("The plan is updated") for s in said)
    if not result.wrote and not said:
        result.message = (f"Nothing to save -- {result.label} already says that, and the plan "
                          "agrees.")
    else:
        result.message = ((f"Saved {result.label}. " if result.wrote else "")
                          + " ".join(said)).strip()


def save_show(show, load_plan: "Callable[[], dict | None]", slots=None, *,
              on_written: "PlanWritten | None" = None) -> list[SaveResult]:
    """`atoo save`: each of the show's sheets that exists, as it stands on
    disk, laid onto the plan in turn (the input list first, as a build reads
    it), each Save reading the plan the one before it wrote (`load_plan`).
    Stops at the first Save refused."""
    out = []
    plan = load_plan()
    for slot in slots or (INPUT_LIST, BUS_SHEET, OUTPUTS_SHEET, USER_SHEET):
        path = show.directory / FILES[slot]
        if not path.is_file():
            continue
        save = {INPUT_LIST: save_input_list, BUS_SHEET: save_bus_sheet,
                OUTPUTS_SHEET: save_outputs_sheet, USER_SHEET: save_user_sheet}[slot]
        result = save(show, plan, on_written=on_written)
        out.append(result)
        if result.refused:
            break
        if result.plan_written:
            plan = load_plan()
    return out
