"""One way to read a sheet's CSV, for every reader of it.

The sheets (`input.csv`, `busses.csv`, `outputs.csv`, `user.csv`) are read
by the engine (a build, verify, Save's overlay) and spliced by the page's
Save (`source_edit`), which keeps every untouched row's exact text. Both go
through this module, so they can never disagree about how many rows a file
has: the records are Python's `csv` reading the file's lines as
`io.StringIO(text, newline="")` gives them, in the default (Excel)
dialect, with a leading byte-order mark ignored. The page's splice used to
count quotes by hand, and one bare `"` in a cell (`12" snare`) made it
merge every following row into one, which a Save then deleted.

`csv` reads a quote in the middle of a cell as the character it is. What
it cannot read is a cell that starts with a quote and does not end with
one where the cell ends: `"12" snare`, or a quote that opens and never
closes, which would swallow every row after it. `check` finds that, by
reading the file strictly, and names the line; a Save refuses such a file
and so does the engine (`input_list`).
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass

BOM = "﻿"


class SheetCsvError(ValueError):
    """A sheet whose CSV cannot be read: `line` is the 1-based line its
    record starts on."""

    def __init__(self, line: int, message: str):
        super().__init__(message)
        self.line = line


@dataclass(frozen=True)
class RawRecord:
    """One record as the file has it: `raw` its text without the line break
    that ends it (a quoted cell may hold line breaks of its own), `end` that
    line break, `fields` what `csv` reads, `line` the 1-based line it starts
    on. A blank line is a record with no fields."""
    raw: str
    end: str
    fields: list
    line: int


def lines(text: str) -> io.StringIO:
    """The file's lines as every reader takes them, the byte-order mark
    left out (Excel's "CSV UTF-8" writes one; the file keeps it)."""
    return io.StringIO(text.removeprefix(BOM), newline="")


#: What a sheet's true/false cell may say, in any case: one vocabulary for the
#: engine and the page.
TRUE_WORDS = frozenset({"true", "1", "yes"})
FALSE_WORDS = frozenset({"false", "0", "no"})

#: What a sheet that is not UTF-8 is refused with: what to do, not a guess
#: at what it was saved as.
NOT_UTF8 = ('the file is not UTF-8 text, so it cannot be read. In your spreadsheet, '
            'save it as "CSV UTF-8" and try again')


def parse_bool(raw: "str | None") -> "bool | None":
    """A true/false cell: True, False, or None for a spelling it is neither."""
    text = (raw or "").strip().lower()
    if text in TRUE_WORDS:
        return True
    if text in FALSE_WORDS:
        return False
    return None


def header_name(raw: "str | None") -> str:
    """A header cell as every reader matches it: no byte-order mark, no
    surrounding spaces, lower case -- `Name`, ` name` and `NAME` are the
    `name` column."""
    return (raw or "").lstrip(BOM).strip().lower()


def duplicate_headers(fields: "list[str] | None") -> list[tuple[str, str]]:
    """Header cells that are one column once read (`Name` and `name`), as
    (first, second) pairs in file order."""
    seen: dict[str, str] = {}
    pairs = []
    for raw in fields or []:
        key = header_name(raw)
        if key and key in seen:
            pairs.append((seen[key], raw))
        else:
            seen.setdefault(key, raw)
    return pairs

# --- a cell a spreadsheet would run as a formula --------------
#
# The engineer opens these sheets in a spreadsheet, and a cell that starts
# with `=`, `+`, `-` or `@` (or a tab or carriage return) is a formula there,
# run when the file opens -- a desk strip named `=...` captured verbatim
# would be one. So every writer puts a `'` before such a cell, which a
# spreadsheet shows as text, and every reader takes it off again, so the
# name round-trips. A lone `-` (the `order` column's "leave this row out")
# and a plain number (`-6`) are left alone: a spreadsheet runs neither.

FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _plain(text: str) -> bool:
    if text == "-":
        return True
    try:
        float(text)
    except ValueError:
        return False
    return True


def cell_out(value) -> str:
    """A cell as a writer puts it in a sheet: a would-be formula behind a `'`."""
    text = "" if value is None else str(value)
    if text and text[0] in FORMULA_START and not _plain(text):
        return "'" + text
    return text


def cell_in(text):
    """A cell as a reader takes it: the `'` a writer put before a would-be
    formula taken off again. Anything else, as written."""
    if (isinstance(text, str) and len(text) > 1 and text[0] == "'"
            and text[1] in FORMULA_START and not _plain(text[1:])):
        return text[1:]
    return text


class _CellReader(csv.DictReader):
    def __next__(self):
        row = super().__next__()
        return {key: cell_in(value) for key, value in row.items()}


def dict_reader(text: str) -> csv.DictReader:
    """`csv.DictReader` over `lines(text)`: the engine's reader, each cell
    through `cell_in`."""
    return _CellReader(lines(text))


def write(columns, rows) -> str:
    """A sheet's text: the header, then each row's cells in `columns` order,
    each through `cell_out`; newline-terminated."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(list(columns))
    for row in rows:
        writer.writerow([cell_out(row.get(column, "")) for column in columns])
    return out.getvalue()


def _split_end(chunk: str) -> tuple[str, str]:
    for term in ("\r\n", "\n", "\r"):
        if chunk.endswith(term):
            return chunk[:-len(term)], term
    return chunk, ""


def scan(text: str, *, strict: bool = False) -> list[RawRecord]:
    """Every record of `text`, with the exact text it came from: the
    records' `raw` and `end` put back together are `text`, byte for byte
    (the byte-order mark stays on the first). `strict` raises
    `SheetCsvError` on a cell `csv` cannot read; otherwise it is read as the
    engine reads it."""
    source = io.StringIO(text, newline="")
    consumed: list[str] = []
    count = [0]

    def feed():
        for n, line in enumerate(source):
            consumed.append(line)
            count[0] += 1
            yield line.removeprefix(BOM) if n == 0 else line

    reader = csv.reader(feed(), strict=strict)
    out: list[RawRecord] = []
    start = 1
    while True:
        try:
            fields = next(reader)
        except StopIteration:
            break
        except csv.Error as exc:
            raise SheetCsvError(start, _words(str(exc), start, count[0])) from None
        raw, end = _split_end("".join(consumed))
        consumed.clear()
        out.append(RawRecord(raw, end, [cell_in(f) for f in fields], start))
        start = count[0] + 1
    if consumed:  # never: the reader takes every line it is fed
        raw, end = _split_end("".join(consumed))
        out.append(RawRecord(raw, end, [], start))
    return out


def _words(error: str, start: int, last: int) -> str:
    if "unexpected end of data" in error:
        return (f"line {start}: a quote opens a cell and never closes, so every line after it "
                f"(to line {last}) would be read as one cell. Close the quote, or remove it.")
    return (f"line {start}: a cell starts with a quote that does not end where the cell ends. "
            f"Put the whole cell in quotes and double the quote inside it "
            f"(\"12\"\" snare\"), or remove the quote at its start.")


def check(text: str, name: str) -> "str | None":
    """What makes `text` unreadable, in words naming `name` and the line,
    or None when every cell reads."""
    try:
        scan(text, strict=True)
    except SheetCsvError as exc:
        return f"{name}, {exc}"
    return None
