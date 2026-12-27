"""Input list (CSV) loading and validation -- FR-1.1.

One row per physical input. Every input socket on a WING is mono, so a row is one mono source and nothing else -- there is no
such thing as a stereo input to list.

No stereo column. Whether two sources are linked into one stereo channel
is computed from the conventions and the source names ("Keys L"/"Keys R"),
so a list that states it as though it were a fact is refused (`stereo` is
one of `FORBIDDEN_COLUMNS`). The desk channel is the optional `channel`
column: a filled cell places the row there; blank, the
conventions place it.

The patch column reads an AES50 stage-box socket written short -- `A20`,
`B 31`, `SB A 3`, `Stagebox A 3` -- as `AES50-A 20` and so on, and the build says which rows it read that way, at INFO.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

# **The one definition of input.csv's columns**: every column a
# list may have, in the order a file Atoo writes has them -- a capture, a new
# list, a column a Save adds -- and the order step 02 and the docs show.
# Everything else reads it from here: capture's header, the columns the page
# is served (and Build 04's subset, `TABLE_COLUMNS`), the columns a Save may
# write (`source_edit.splice_input_list`) and the docs' table, which
# `tests/test_input_columns.py` holds to it.
#
# Column order is NOT significant to this loader -- every read goes through
# csv.DictReader, by header name -- so a file in any order loads the same,
# and a Save keeps a file's own order. It matters to the person holding the
# sheet: the band's own `order` number first when a list has one, then the
# desk `channel` a row goes on and the `patch` it comes from (strip, then
# socket, as the desk's own sheet reads), the input's own columns, the
# DCAs and mute groups it is in, `notes`, which nothing reads, and last the
# engineer's own `stagebox` label (`A 1`, `Pink 12`), carried as
# written and never read as a socket: no build, verify or apply looks at it.
ALL_COLUMNS = (
    "order", "channel", "patch", "name", "category", "type", "model", "phantom", "preset",
    "dca", "mute_group", "notes", "stagebox",
)
REQUIRED_COLUMNS = ("name", "category", "type", "phantom")
#: The columns Build's step 04 draws in its Channels table; the rest of a
#: row (its `order`, `model`, `preset`, `notes` and `stagebox`) folds open
#: under it.
TABLE_COLUMNS = tuple(c for c in ALL_COLUMNS
                      if c not in ("order", "model", "preset", "notes", "stagebox"))

# The desk sheets' three optional columns (approved 2026-10-25):
# the desk channel a row goes on,
# and the DCAs and mute groups it is in. `atoo capture` writes all three from
# the desk. A filled cell is the engineer's word: a build places the channel
# and sets its membership by it (`reply_expand.apply_stated_columns`), a Save in Build's step 04 carries it into the plan (`atoo/sheets.py`),
# and a captured show's plan agrees with it. `verify_plan` warns where a plan
# does not follow a filled cell (`input-list.column-not-followed`), so a cell
# that has no effect never looks honoured.
CHANNEL_COLUMN = "channel"
DCA_COLUMN = "dca"
MUTE_GROUP_COLUMN = "mute_group"
LIST_SEPARATOR = ";"
#: The desk sheets' three, as a group: the columns a capture fills from the
#: desk that a hand-written list may leave out.
SHEET_COLUMNS = (CHANNEL_COLUMN, DCA_COLUMN, MUTE_GROUP_COLUMN)
_CHANNEL_CELL = re.compile(r"^(?:(?P<ch>\d+)|aux\s*(?P<aux>\d+))$", re.IGNORECASE)

# The `order` column (FR-1.1). Optional. A cell holds
# the band's OWN input number -- usually the split from their IEM rack, or
# the way they patch a stage box -- or `-`, which means "skip": the row
# stays in the file and is left out of the next build entirely. Blank is
# an ordinary included row with no number.
#
# The number does NOT set the desk channel, and nothing in code reads it
# as one: channel order is the conventions' to compute (FR-1.1), and this
# column is not the `channel` column FORBIDDEN_COLUMNS refuses. It reaches
# the model as data, with the row, so an instruction such as "Patch the
# inputs according to the band's channel order numbers" can use it.
ORDER_COLUMN = "order"
SKIP_MARK = "-"

# A **socket** is the physical input on the desk; a **patch** is the
# connection from a channel to it -- and the column says where each source
# is patched, so it is `patch` (it was `socket` until 2026-09-28; that name is refused now, below, rather than read).
PATCH_COLUMN = "patch"

# Columns an input list must NOT have -- the clearest possible signal that
# whatever produced this file assumed the old, rejected design (FR-1.1).
# Ignoring them silently would be worse than refusing: the file would load,
# the column would have no effect, and the plan would quietly contradict
# what the sheet appears to say.
FORBIDDEN_COLUMNS = {"channel_number", "ch", "stereo", "socket"}

_FORBIDDEN_REASONS = {
    # Read as `patch`: refused, so a file headed the old way
    # does not load with every patch silently dropped.
    "socket": "the column is called 'patch' now: rename the header 'patch'",
    "channel_number": "the desk channel goes in the 'channel' column (1-40, or "
                      "'Aux 1'-'Aux 8')",
    "ch": "the desk channel goes in the 'channel' column (1-40, or 'Aux 1'-'Aux 8')",
    "stereo": "every input socket on a WING is mono, so no row is "
              "stereo. Linking two sources into one stereo channel is a decision "
              "made from the conventions and the source names ('Keys L'/'Keys R'), "
              "not a property of an input -- state it in the conventions file, "
              "where the exceptions live too ('overheads stay mono')",
}


class InputListError(ValueError):
    """Raised for any problem with an input list file -- always names the
    row (1-based, header excluded) and column responsible, never a bare
    parse failure. Matches the project's standing rule: never silently
    coerce or swallow a malformed input."""


class NoInputRows(InputListError):
    """The file is a header and nothing else. Still an error to build from --
    there is nothing to build -- but not a fault in the file: it is how a new
    list starts (Build's New file writes exactly this), so a page can say "no
    rows yet" rather than "this file is wrong"."""


@dataclass(frozen=True)
class InputRow:
    name: str
    category: str
    type: str
    phantom: bool
    model: str = ""
    notes: str = ""
    # The engineer's own stage-box label, `A 1` or `Pink 12`:
    # informational, carried as written, never parsed as a socket.
    stagebox: str = ""
    # Optional, free text like "LCL 3" or "AES50-A 12" -- where this
    # source is patched: which physical socket it is plugged into (FR-1.5's
    # io.in.{group}.{socket}). The `patch` column.
    # Blank is legitimate: the compiler auto-assigns sequentially within a
    # default group when unstated (compiler.py), not a modeling error the
    # way a channel-number column is -- unlike channel order (a matching/
    # ordering *policy* the conventions file computes), which physical
    # jack a source is cabled into is a fact about this specific show, so
    # it belongs here, on the input list, same as model/phantom.
    patch: str = ""
    # `OFF` in the patch column: the channel is
    # patched from nothing. `patch` is then blank, so every reader that
    # looks for a stated socket finds none; what acts on it reads this.
    unpatched: bool = False
    # The patch cell as the file wrote it, when it was a stage-box
    # shorthand (`A20`, `SB A 3`) that `patch` holds in its
    # canonical spelling (`AES50-A 20`). Empty otherwise.
    patch_as_written: str = ""
    # Optional: the name of a preset in Atoo's preset library (the
    # `preset` column). Like a stated patch it is the
    # engineer's word about this row and WINS over whatever the conventions
    # and instructions led the model to choose -- `reply_expand.
    # apply_stated_presets` puts it on the channel after the reply is
    # expanded, and `verify_plan` warns when a plan disagrees. Matched the
    # forgiving way every preset name is (`presets.normalize_preset_name`),
    # and left as written here: whether the library has it is `verify`'s
    # `preset.unknown`, not a reason to refuse the list.
    preset: str = ""
    # The `order` cell as written, stripped: the band's own input number
    # ("7"), SKIP_MARK, or "" (ORDER_COLUMN above). Validated on read.
    order: str = ""
    # The desk sheets' columns (CHANNEL_COLUMN above): `("ch", 9)` or
    # `("aux", 3)`, or None when blank; the DCA and mute-group names, in order.
    channel: "tuple[str, int] | None" = None
    dca: tuple = ()
    mute_group: tuple = ()

    @property
    def skipped(self) -> bool:
        """`-` in the order column: left out of the next build."""
        return self.order == SKIP_MARK

    @property
    def band_number(self) -> "int | None":
        """The band's own input number, when the order cell gives one."""
        return int(self.order) if self.order.isdigit() else None

    def cells(self) -> dict:
        """Every column of `ALL_COLUMNS`, as the file's cells say it: the
        channel as `9` or `Aux 3`, the groups joined by `;`, an unpatched
        row's patch as `OFF`. `phantom` stays a bool."""
        channel = ""
        if self.channel is not None:
            bank, number = self.channel
            channel = f"Aux {number}" if bank == "aux" else str(number)
        values = {"order": self.order, "channel": channel,
                  "patch": "OFF" if self.unpatched else (self.patch_as_written or self.patch),
                  "name": self.name,
                  "category": self.category, "type": self.type, "model": self.model,
                  "phantom": self.phantom, "preset": self.preset,
                  "dca": LIST_SEPARATOR.join(self.dca),
                  "mute_group": LIST_SEPARATOR.join(self.mute_group), "notes": self.notes,
                  "stagebox": self.stagebox}
        return {column: values[column] for column in ALL_COLUMNS}


class InputRows(list):
    """The rows a build reads -- a plain list of `InputRow` -- carrying
    the rows `-` left out as ``.skipped``, so a reader that meets a plan
    channel for one (a plan built before the row was skipped) can say
    that, rather than call it invented (`verify_plan`)."""
    skipped: list = []


def _parse_order(raw: str, *, row_num: int) -> str:
    text = raw.strip()
    if text in ("", SKIP_MARK):
        return text
    if text.isdigit() and int(text) >= 1:
        return text
    raise InputListError(
        f"row {row_num}: column 'order' must be the band's input number (1, 2, ...), "
        f"'-' to skip the row, or blank -- got {raw!r}"
    )


def _parse_bool(raw: str, *, row_num: int, column: str) -> bool:
    from atoo import sheet_csv

    value = sheet_csv.parse_bool(raw)
    if value is not None:
        return value
    raise InputListError(
        f"row {row_num}: column {column!r} must be TRUE or FALSE, got {raw!r}"
    )


def _parse_channel(raw: str, *, row_num: int) -> "tuple[str, int] | None":
    text = raw.strip()
    if not text:
        return None
    m = _CHANNEL_CELL.match(text)
    if m:
        bank, number = ("ch", int(m.group("ch"))) if m.group("ch") else ("aux", int(m.group("aux")))
        from atoo.console_facts import CAPACITY
        if 1 <= number <= CAPACITY[bank]:
            return bank, number
    raise InputListError(
        f"row {row_num}: column 'channel' must be a desk channel, 1-40 or 'Aux 1'-'Aux 8', "
        f"or blank -- got {raw!r}")


def _parse_names(raw: str) -> tuple:
    return tuple(part.strip() for part in raw.split(LIST_SEPARATOR) if part.strip())


def parse_input_list(text: str, *, include_skipped: bool = False) -> list[InputRow]:
    """Parse already-read CSV text. Raises InputListError on any problem,
    with the specific row/column at fault -- never returns a partially
    valid result.

    A row skipped with `-` in the `order` column is left out of what this
    returns, so every reader that builds, verifies or reconciles from the
    list sees the same rows the build did. It is still read and checked
    like any other row -- it stays in the file, and turning it back on
    must not surface an error nobody saw -- except that its name may
    repeat an included row's (a festival list can keep two bands' "Kick",
    one of them off). `include_skipped=True` returns every row, in file
    order: the editor's view."""
    # Excel's "CSV UTF-8" starts the file with a byte-order mark; left
    # in, it glues itself to the first column's name and that column
    # silently reads empty. The file keeps it -- Excel needs
    # it to reopen the list without garbling accents.
    # One reader for the engine and the page's Save (`sheet_csv`), so the two always see the same rows; a cell `csv` cannot read
    # is refused here, naming its line, rather than read some other way.
    from atoo import sheet_csv

    problem = sheet_csv.check(text, "input list")
    if problem:
        raise InputListError(problem)
    reader = sheet_csv.dict_reader(text)
    if reader.fieldnames is None:
        raise InputListError("input list is empty -- no header row found")
    # The header is read as every reader reads it: `Name`,
    # ` name` and `name` are one column, so a header holding two of them
    # names one column twice and is refused.
    twice = sheet_csv.duplicate_headers(reader.fieldnames)
    if twice:
        first, second = twice[0]
        raise InputListError(f"the header has {first.strip()!r} and {second.strip()!r}, which "
                             "are one column -- keep one of them")
    reader.fieldnames = [sheet_csv.header_name(f) for f in reader.fieldnames]

    fieldnames = set(reader.fieldnames)
    patch_key = PATCH_COLUMN
    missing = [c for c in REQUIRED_COLUMNS if c not in fieldnames]
    if missing:
        raise InputListError(
            f"input list is missing required column(s): {', '.join(missing)}"
        )
    forbidden = sorted(fieldnames & FORBIDDEN_COLUMNS)
    if forbidden:
        raise InputListError(
            "input list has column(s) it must not have: "
            + "; ".join(f"{c!r} -- {_FORBIDDEN_REASONS[c]}" for c in forbidden)
        )

    rows: list[InputRow] = []
    seen_names: dict[str, str] = {}
    for row_num, raw_row in enumerate(reader, start=2):  # header is line 1
        name = (raw_row.get("name") or "").strip()
        category = (raw_row.get("category") or "").strip()
        type_ = (raw_row.get("type") or "").strip()
        model = (raw_row.get("model") or "").strip()
        notes = (raw_row.get("notes") or "").strip()
        stagebox = (raw_row.get("stagebox") or "").strip()
        patch = (raw_row.get(patch_key) or "").strip()
        unpatched = patch.upper() == "OFF"
        if unpatched:
            patch = ""
        patch_as_written = ""
        short = stage_box_shorthand(patch)
        if short is not None:
            patch_as_written, patch = patch, format_socket(*short)
        preset = (raw_row.get("preset") or "").strip()
        order = _parse_order(raw_row.get(ORDER_COLUMN) or "", row_num=row_num)
        skipped = order == SKIP_MARK

        # Every blank required column at once: naming them one
        # per Save cost a round trip for each.
        blank = [repr(column) for column, value
                 in (("name", name), ("category", category), ("type", type_)) if not value]
        if blank:
            listed = (blank[0] if len(blank) == 1
                      else ", ".join(blank[:-1]) + " and " + blank[-1])
            verb = "is" if len(blank) == 1 else "are"
            raise InputListError(f"row {row_num}: {listed} {verb} required and cannot be blank")

        if not skipped:
            # By the key every matcher uses: `Kick` and `KICK`
            # are one source to the reconciliation and a Save, so two of them
            # would read each other's row.
            key = _row_key(name)
            if key in seen_names:
                first = seen_names[key]
                raise InputListError(
                    f"row {row_num}: duplicate input name {name!r}" if first == name else
                    f"row {row_num}: input name {name!r} differs only in case or spacing from "
                    f"{first!r} above, and Atoo reads them as one name -- rename one")
            seen_names[key] = name

        phantom = _parse_bool((raw_row.get("phantom") or "").strip(), row_num=row_num, column="phantom")

        rows.append(
            InputRow(
                name=name,
                category=category,
                type=type_,
                phantom=phantom,
                model=model,
                notes=notes,
                stagebox=stagebox,
                patch=patch,
                unpatched=unpatched,
                patch_as_written=patch_as_written,
                preset=preset,
                order=order,
                channel=_parse_channel(raw_row.get(CHANNEL_COLUMN) or "", row_num=row_num),
                dca=_parse_names(raw_row.get(DCA_COLUMN) or ""),
                mute_group=_parse_names(raw_row.get(MUTE_GROUP_COLUMN) or ""),
            )
        )

    if not rows:
        raise NoInputRows("input list has a header but no data rows")
    if include_skipped:
        return rows
    included = InputRows(row for row in rows if not row.skipped)
    included.skipped = [row for row in rows if row.skipped]
    if not included:
        raise InputListError(
            f"every row of the input list is skipped ('{SKIP_MARK}' in the 'order' column), "
            "so there is nothing to build -- clear the '-' on the rows this show uses")
    return included


def load_input_list(path: str, *, include_skipped: bool = False) -> list[InputRow]:
    return parse_input_list(read_text(path), include_skipped=include_skipped)


def read_text(path) -> str:
    """An input list's text, as the file has it. A file that is not UTF-8 --
    a spreadsheet's "Unicode text", a list with one byte from another
    encoding -- is an InputListError saying what to do, not a
    traceback."""
    from atoo import sheet_csv

    try:
        return Path(path).read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        raise InputListError(sheet_csv.NOT_UTF8) from None


def skipped_rows(text: str) -> list[InputRow]:
    """The rows `-` in the `order` column leaves out of the next build,
    in file order. Raises InputListError as `parse_input_list` does."""
    return [row for row in parse_input_list(text, include_skipped=True) if row.skipped]


def build_text(text: str) -> str:
    """The input list as the build hands it to the model: ``text`` with
    every skipped row taken out and everything else -- the header, the
    `order` column and its numbers, quoting, line endings -- exactly as
    the file has it -- except that a stage-box shorthand in a patch cell
    (`A20`) is written out as the socket the build reads it as
    (`AES50-A 20`), so the model and the build agree. A list
    with neither comes back unchanged, to the byte. Raises InputListError
    as `parse_input_list` does."""
    from atoo.source_edit import read_records, splice_input_list

    rows = parse_input_list(text, include_skipped=True)
    if any(row.patch_as_written for row in rows):
        # Every row, in place: a row the splice is not handed is removed.
        text, _ = splice_input_list(text, [
            {"line": i, "values": {"patch": row.patch} if row.patch_as_written else {}}
            for i, row in enumerate(rows)])
    if not any(row.skipped for row in rows):
        return text
    header, records, header_end = read_records(text)
    if len(records) != len(rows):  # a parse the two readers disagree on: keep it whole
        raise InputListError("could not line the input list's rows up to leave the skipped "
                             "ones out -- check the file for a stray quote")
    head = text[:len(text) - len("".join(r.raw + r.end for r in records))]
    kept = "".join(r.raw + r.end for r, row in zip(records, rows) if not row.skipped)
    return head + kept


def shorthand_finding(rows: list[InputRow], where: str = "input list"):
    """The one INFO a build gives for the patch cells it read as AES50
    stage-box sockets from a short spelling (`A20` -> `AES50-A 20`), naming each row; None when there are none."""
    from atoo.diagnostics import Diagnostic, Severity

    read = [row for row in rows if row.patch_as_written and not row.skipped]
    if not read:
        return None
    each = "; ".join(f"{row.name} {row.patch_as_written!r} as {row.patch}" for row in read)
    return Diagnostic(
        severity=Severity.NOTE, code="input-list.patch-shorthand", where=where, source="build",
        message=(f"{len(read)} patch cell(s) read as AES50 stage-box sockets "
                 f"(A, B and C are the desk's AES50 ports): {each}"),
        fix="write the socket out (AES50-A 20) to say it in the desk's own words; "
            "a cell that meant something else needs its real group",
    )


def unread_columns_finding(text: str, where: str = "input list"):
    """The one NOTE a build gives for header cells that are none of
    `ALL_COLUMNS` (a sheet's own `Desc`, `Mic`, `Stand`): Atoo's code does not
    read them -- the file goes to the model as written, so the model sees
    them -- and the first build says so, naming each as the file spells it.
    A refused column (`FORBIDDEN_COLUMNS`) is an error elsewhere. None when
    every column is known, or the header cannot be read."""
    import csv
    import io

    from atoo import sheet_csv
    from atoo.diagnostics import Diagnostic, Severity

    try:
        header = next(csv.reader(io.StringIO(text.lstrip(sheet_csv.BOM))), None)
    except csv.Error:
        return None
    unread = [cell.strip() for cell in header or []
              if cell.strip() and sheet_csv.header_name(cell) not in ALL_COLUMNS
              and sheet_csv.header_name(cell) not in FORBIDDEN_COLUMNS]
    if not unread:
        return None
    named = ", ".join(repr(c) for c in unread)
    return Diagnostic(
        severity=Severity.NOTE, code="input-list.unread-columns", where=where, source="build",
        message=(f"{len(unread)} input-list column(s) Atoo's code does not read: {named}. "
                 "The model sees them as written; nothing in the plan is set from them by code"),
        fix=("a column that means one of Atoo's (a mic's model is `model`, the desk channel "
             "`channel`, a note `notes`) needs that header; any other is carried as written"),
    )


def skip_finding(rows: list[InputRow], where: str = "input list"):
    """The one INFO a build gives for the rows it left out (`-` in the
    `order` column), naming each; None when there are none."""
    from atoo.diagnostics import Diagnostic, Severity

    skipped = [row for row in rows if row.skipped]
    if not skipped:
        return None
    names = ", ".join(row.name for row in skipped)
    return Diagnostic(
        severity=Severity.NOTE, code="input-list.skipped", where=where, source="build",
        message=(f"{len(skipped)} input-list row(s) skipped ('{SKIP_MARK}' in the 'order' "
                 f"column) and left out of this build: {names}"),
        fix="clear the '-' in a row's order cell (in Build step 02, or in input.csv) "
            "to build it again",
    )


# --------------------------------------------------------------------------
# The `patch` column's own little grammar (FR-1.5): "AES50-A 12" -> ("A", 12).
#
# Moved here from compiler.py when the deterministic compile path was retired. It is input-list parsing, not plan derivation -- it reads a
# column of this file's own format -- so this is where it belonged all along;
# living in the compiler was an accident of which module needed it first.
# `verify_plan.py` is the other caller.
# --------------------------------------------------------------------------

# Physical input/output group vocabulary, confirmed against real hardware
# and Behringer's WING Remote Protocols document --
# io.in/io.out.{group}.{n}. Used for both a row's own `patch` column
# (FR-1.5's patch) and a conventions file's physical-output-socket clause
# (FR-1.9). Includes PLAY (the console's own USB-stick player, 4 sources)
# since 2026-09-10 -- a real aux.* strip's source can be PLAY.{n}, not
# just a physical jack group (confirmed against Festival_STANDALONE.snap
# alongside the rest of the aux-bank work; see wing-console-model.md).
# Still deliberately excludes OSC/REC (internal oscillator, recorder tap)
# -- neither is something a live input list or an output destination
# would ever name.
_GROUP_ALIASES = {
    "local": "LCL", "lcl": "LCL",
    "aes50a": "A", "aes50-a": "A",
    "aes50b": "B", "aes50-b": "B",
    "aes50c": "C", "aes50-c": "C",
    "stageconnect": "SC", "sc": "SC",
    "usb": "USB",
    "card": "CRD", "crd": "CRD",
    "module": "MOD", "mod": "MOD",
    "aux": "AUX",
    "user": "USR", "usr": "USR",
    "aesebu": "AES", "aes": "AES",
    "play": "PLAY",
}

# On 2026-09-20, `"sdcard": "CRD"` was removed from the table
# above, and it is worth saying why out loud because the entry looked
# harmless for as long as it existed. **CRD is the expansion
# card, not the SD card; the SD card is used by WING LIVE** -- so an
# input list whose patch column said "SD card 3" was silently patched to
# socket 3 of the *expansion card*, a different piece of hardware, and
# nothing anywhere reported it. That is the precise failure to avoid:
# a confident wrong friendly name producing a plausible patch
# nobody catches.
#
# With the alias gone, "SD card 3" no longer parses, and an unparsable
# socket is already reported -- `verify_plan`'s
# `patch.unparsable-stated-socket` warning says the plan's patch for that
# row could not be checked. Refusing loudly is the correct answer here
# rather than re-pointing the alias at something else, because the SD
# card is **not an input group at all**: it is the storage behind WING
# LIVE, whose patching this project cannot yet represent.
#
# `"module": "MOD"` stayed while `console_facts` dropped MOD's friendly
# label -- a deliberate asymmetry, flagged for the engineer to overrule
# if they disagreed. The question is moot now rather than answered: MOD was
# settled on 2026-09-21 as the AoIP module bay (Dante or WSG, 64 in
# and 64 out, `/$syscfg/opt_mod`) from the protocol PDF and our own walk,
# so both tables point the same way and "Module 3" means what the console
# means by it.
#
# **`"dante"` is deliberately NOT in the table above, and must not be
# added.** Dante is available as *either* bay -- the W-DANTE extension
# card, which is `CRD`, or the internal Dante module, which is `MOD`
# (PDF p.256). The word does not say which hardware it means, so an
# alias for it would resolve a coin-flip to one of two different pieces
# of hardware silently: the "SD card 3" mistake one slot over. `"wsg"`
# and `"aoip"` are left out for the same reason -- WSG is also both a
# card (`WDWSG`) and a module. An engineer who knows which bay theirs is
# in can write `CRD 3` or `MOD 3`, both of which parse; one who writes
# "Dante 3" gets `patch.unparsable-stated-socket` and a question, which
# is the correct outcome and is covered by a test so it stays that way.

# Found the hard way: every entry above was a FRIENDLY name,
# so four groups the console itself names -- CRD, MOD, AUX, USR -- were
# refused by their own token. "CRD 64" is exactly how the hardware, this
# project's own `console_facts.INPUT_SOCKETS`, and the engineer all write
# that socket, and it did not parse. Guarded rather than re-fixed by
# hand: any group in the socket vocabulary must be spellable the way it
# is spelled everywhere else.
#
# A/B/C are the deliberate exception here: "A 1" is not read by this
# grammar. It is read, as AES50-A 1, by `stage_box_shorthand` below
# (the maintainer's answer, "Convert A20, A 20 to AES50-A 20,
# B31/'B 31' to AES50-B 31"), which the patch column alone uses, and the
# build says so at INFO. Everything Atoo writes keeps the network spelled
# out -- "AES50-A 1", never "A 1" (`_GROUP_DISPLAY` below). OSC/REC stay
# out too, per this section's own header comment.
_SELF_SPELLABLE = {"LCL", "SC", "USB", "CRD", "MOD", "AES", "PLAY", "AUX", "USR"}
assert all(g.lower() in _GROUP_ALIASES for g in _SELF_SPELLABLE), (
    "a socket group the console names is not spellable by its own token"
)

_SOCKET_SPEC_RE = re.compile(r"^\s*(?P<group>[A-Za-z][A-Za-z0-9/\- ]*?)\s+(?P<n>\d+)\s*$")

# --------------------------------------------------------------------------
# How a SENTENCE names a socket group -- the conventions, an instruction,
# a rider's line -- as opposed to the patch column above, which stays the
# strict "<group> <number>" grammar. Shared by the readers of sentences:
# `intent_build.stated_sockets` (outputs), `instructed_channels.stated_sockets`
# (inputs) and `intent_compile.input_boxes` (the stage boxes inputs may go to).
#
# Only names that cannot mean two things: "stage box A" and "SB A" are
# AES50-A (a WING's stage boxes hang off its AES50 ports); "card" is the
# expansion card (CRD), "module" the AoIP module (MOD), "AES/EBU" the AES
# socket pair. "Dante" is NOT read: on a WING it is either the W-DANTE
# card (CRD) or the Dante module (MOD), and a confident guess between two
# pieces of hardware patches the wrong one with nothing to say so (the
# "SD card" note above). A bare "AES 1" is not read as AES/EBU either:
# "AES 1" and "AES50-A 1" are different sockets, and the two are easily
# confused.
# --------------------------------------------------------------------------

#: An AES50 stage box in words: "AES50-A", "AES 50 B", "stage box A", "stagebox-C", "SB A".
TEXT_BOX = r"(?:aes\s?50|stage\s?box|sb)[\s-]?(?P<box>[abc])(?![a-z])"
#: Any other group in words, and the group it is.
TEXT_GROUP_WORDS = {"local": "LCL", "lcl": "LCL", "usb": "USB", "aux": "AUX",
                    "stageconnect": "SC", "sc": "SC", "card": "CRD", "expansioncard": "CRD", "crd": "CRD",
                    "module": "MOD", "aoipmodule": "MOD", "mod": "MOD", "aes/ebu": "AES", "aes-ebu": "AES",
                    "aesebu": "AES"}
TEXT_GROUP = (r"(?P<word>local|lcl|usb|aux|stage\s?connect|sc|(?:expansion\s+)?card|crd|(?:aoip\s+)?module|mod|"
              r"aes\s?[/-]?\s?ebu)(?![a-z])")


def text_group(match) -> str | None:
    """The group a `TEXT_BOX` / `TEXT_GROUP` match names (`box` or `word`)."""
    box = match.groupdict().get("box")
    if box:
        return box.upper()
    word = match.groupdict().get("word")
    return TEXT_GROUP_WORDS.get(re.sub(r"\s+", "", word.casefold())) if word else None


#: A patch cell naming an AES50 stage-box socket short: `A20`,
#: `A 20`, `B31`, `C 7`, `SB A 3`, `Stagebox A 3`, `Stage box B 12`. The box
#: words are `TEXT_BOX`'s, the one vocabulary for them.
_SHORTHAND_RE = re.compile(rf"^\s*(?:{TEXT_BOX}|(?P<bare>[abc]))\s*(?P<n>\d+)\s*$", re.IGNORECASE)


def stage_box_shorthand(raw: str) -> tuple[str, int] | None:
    """`"A20"` -> `("A", 20)`, `"SB A 3"` -> `("A", 3)`: a patch cell that
    names an AES50 socket short. None for anything `parse_socket_spec`
    already reads (`AES50-A 20`, `LCL 3`) and for anything else, so a
    caller can tell a shorthand, which it says it read, from the
    canonical spelling."""
    text = (raw or "").strip()
    if not text or parse_socket_spec(text) is not None:
        return None
    m = _SHORTHAND_RE.match(text)
    if not m:
        return None
    return (m.group("box") or m.group("bare")).upper(), int(m.group("n"))


def _normalize_group(raw: str) -> str | None:
    key = re.sub(r"[\s\-]+", "", raw.strip().lower())
    return _GROUP_ALIASES.get(key)

def parse_socket_spec(raw: str) -> tuple[str, int] | None:
    """"LCL 3" -> ("LCL", 3). None if the group isn't in the known
    vocabulary or the text doesn't match "<group> <number>" at all --
    caller's job to warn, this just refuses to guess at a malformed or
    unrecognized spec rather than silently produce something wrong."""
    m = _SOCKET_SPEC_RE.match(raw)
    if not m:
        return None
    group = _normalize_group(m.group("group"))
    if group is None:
        return None
    return group, int(m.group("n"))


# How each group is SPELLED back to a human -- the inverse of the aliases
# above, and the reason this lives next to them: a socket parsed from an
# input list and a socket printed in a finding must be the same words, or
# an operator cannot copy one into the other. Only the AES50 networks
# need a mapping; every other group's token is already how it is written.
# "AES50-A 12", never "A12" -- "AES 1" (AES/EBU, 2 sockets)
# and "AES50-A 1" are different sockets, and the one confusion this
# project has already watched a model make 19 times in a row.
_GROUP_DISPLAY = {"A": "AES50-A", "B": "AES50-B", "C": "AES50-C"}


def format_socket(group: str, n: int) -> str:
    """`("A", 12)` -> `"AES50-A 12"`; `("LCL", 3)` -> `"LCL 3"`. The exact
    spelling `parse_socket_spec` accepts, so anything this prints can be
    pasted straight back into an input list's patch column or a watch
    condition's `patch` value."""
    return f"{_GROUP_DISPLAY.get(group, group)} {n}"


# The older private spelling, kept as an alias because `verify_plan.py`
# and the tests were written against it.
_parse_socket_spec = parse_socket_spec


# --------------------------------------------------------------------------
# One patch cell, checked the way the build will read it (found in UI
# testing, 2026-09-28: step 02's Patch is edited in place, and a value that
# cannot be a socket is refused inline). This is NOT a second grammar: the
# parse is `parse_socket_spec` above, the spelling is `format_socket`, and
# the bound is `console_facts.input_socket_limit` -- the calls `verify_plan`
# and `apply` make. It only puts their verdict into words a cell can show.
# Read-only: nothing is written anywhere. `GET /api/build/validate-patch`
# (webui.py) is its only caller.
# --------------------------------------------------------------------------

# "AES50-A 15-16", "LCL 1/2", "LCL 1+2": a stereo pair in one cell. The
# grammar above takes one socket per row -- a stereo source is two rows
# (docs/user/input-lists.md) -- so this is recognised only to say that,
# rather than the bare "not <group> <number>".
_STEREO_RANGE_RE = re.compile(
    r"^\s*(?P<group>[A-Za-z][A-Za-z0-9/\- ]*?)\s+(?P<a>\d+)\s*[-/+&]\s*(?P<b>\d+)\s*$")

# The groups a person writes, in the order a refusal lists them.
_GROUP_EXAMPLES = "LCL, AES50-A, AES50-B, AES50-C, SC, USB, CRD, MOD, AUX, USR, AES, PLAY"


def check_patch(raw: str | None, console_model: str | None = None) -> dict:
    """The verdict on one input-list patch cell.

    Returns `ok`, `patch` (the canonical spelling: what `format_socket`
    prints and `parse_socket_spec` reads back), `group`, `number`, `limit`
    (the highest socket of that group on `console_model`), `model`,
    `error` (a short reason, when not ok) and `note`. A blank cell is ok:
    the build chooses a socket, with an INFO note.

    `console_model` None checks against the console's address space
    (`console_facts.INPUT_SOCKETS`) and says so in `note`, because the
    local and aux jacks differ panel to panel. An unknown model raises
    `console_facts.UnknownConsoleModel`, as `panel_for` does.
    """
    from atoo import console_facts

    if console_model is not None:
        console_facts.panel_for(console_model)  # raises on an unknown model
    text = (raw or "").strip()
    out: dict = {"ok": False, "value": raw or "", "patch": None, "group": None,
                 "number": None, "limit": None, "model": console_model,
                 "error": None, "note": None}
    if not text:
        out.update(ok=True, patch="", note="blank: the build chooses a socket, with an INFO note")
        return out
    if text.upper() == "OFF":
        out.update(ok=True, patch="OFF", note="OFF: the channel is patched from nothing")
        return out
    parsed = parse_socket_spec(text)
    short = None if parsed is not None else stage_box_shorthand(text)
    if short is not None:
        parsed = short
        out["note"] = f"read as {format_socket(*short)}: A, B and C are the desk's AES50 ports"
    if parsed is None:
        stereo = _STEREO_RANGE_RE.match(text)
        group = _normalize_group(stereo.group("group")) if stereo else None
        if group:
            a, b = int(stereo.group("a")), int(stereo.group("b"))
            out["error"] = (f"one socket per row: a stereo source is two rows, "
                            f"{format_socket(group, a)} and {format_socket(group, b)}")
        elif _SOCKET_SPEC_RE.match(text) or stereo:
            name = (_SOCKET_SPEC_RE.match(text) or stereo).group("group").strip()
            out["error"] = f"{name!r} is not a socket group ({_GROUP_EXAMPLES})"
        else:
            out["error"] = "not '<group> <number>', e.g. LCL 3 or AES50-A 12"
        return out
    group, number = parsed
    spelled = _GROUP_DISPLAY.get(group, group)
    out.update(group=group, number=number, patch=format_socket(group, number))
    if console_model is None:
        limit = console_facts.INPUT_SOCKETS.get(group, 0)
        label = "the console"
        out["note"] = "; ".join(filter(None, [
            out["note"], "no console model chosen: checked against the console's address "
                         "space; LCL and AUX depend on the model"]))
    else:
        limit = console_facts.input_socket_limit(group, console_model)
        label = console_facts.CONSOLE_MODELS[console_model]["label"]
    out["limit"] = limit
    if limit <= 0:
        out["error"] = f"{label} has no {spelled} inputs"
    elif not 1 <= number <= limit:
        out["error"] = f"{spelled} {number} is out of range: {label} has {spelled} 1-{limit}"
    else:
        out["ok"] = True
    return out


# --------------------------------------------------------------------------
# The `preset` column: which rows feed a plan channel,
# and the preset they state for it. Shared by `reply_expand` (which puts it
# on the channel) and `verify_plan` (which checks a plan agrees), so the two
# can never read the column differently.
# --------------------------------------------------------------------------

def _row_key(name) -> str:
    return re.sub(r"\s+", " ", str(name or "")).strip().casefold()


def rows_feeding(channel: dict, rows, pair_row: "InputRow | None" = None) -> list[InputRow]:
    """The input-list rows a plan channel is made from, first row first:
    the row its `source.input` names (else its `name`, as reconciliation
    reads it), and for a stereo channel the second row too.

    The plan names only a pair's FIRST row. The second is `pair_row` when
    the caller knows it (the reply's `pair`, while it is being expanded);
    otherwise it is the row whose stated patch is the channel's other
    socket -- the same match `verify_plan`'s reconciliation makes."""
    if not isinstance(channel, dict):
        return []
    by_key = {_row_key(row.name): row for row in rows or ()}
    source = channel.get("source") if isinstance(channel.get("source"), dict) else {}
    first = by_key.get(_row_key(source.get("input") or channel.get("name")))
    out = [first] if first is not None else []
    if pair_row is not None:
        if pair_row not in out:
            out.append(pair_row)
        return out
    patch = channel.get("patch") if isinstance(channel.get("patch"), dict) else {}
    sockets = [n for n in patch.get("sockets") or [] if isinstance(n, int)]
    if source.get("stereo") and len(sockets) == 2 and patch.get("group"):
        for row in rows or ():
            if row in out or not row.patch:
                continue
            if parse_socket_spec(row.patch) == (patch["group"], sockets[1]):
                out.append(row)
                break
    return out


def stated_preset(feeding: list[InputRow]) -> "tuple[str, InputRow, list[InputRow]] | None":
    """The preset the input list states for a channel fed by `feeding`
    (from `rows_feeding`): `(name, the row it is taken from, the rows that
    state a DIFFERENT one)`, or None when no row states one.

    A stereo pair's two rows should name the same preset (compared the
    forgiving way, `presets.normalize_preset_name`). One row naming it is
    enough -- it is the channel's preset. When the two disagree, the
    FIRST row's wins: it is the row the channel is named from, and the
    one whose socket the pair is patched from. A judgement, not a physical
    error -- the strip works either way -- so it is never a refusal; the
    rows that lost are returned so the caller can say so."""
    from atoo.presets import normalize_preset_name

    stating = [row for row in feeding if row.preset]
    if not stating:
        return None
    chosen = stating[0]
    target = normalize_preset_name(chosen.preset)
    others = [row for row in stating[1:] if normalize_preset_name(row.preset) != target]
    return chosen.preset, chosen, others
