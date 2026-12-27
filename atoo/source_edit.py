"""Editing the three files a build reads, from the Setup page, without
rewriting them.

These files are also edited in other editors (Obsidian, say) as well as on
the page, so the page is a second editor of a file that is the user's, and
it behaves like one:

* **Saving a file nobody changed leaves it byte-identical** -- nothing
  is written at all.
* **Conventions and instructions are saved whole**, as the step's one
  editor holds them, in the file's own line ending (`replace_text`).
* **The input list is spliced by row.** An untouched row
  keeps its exact text -- quoting, spacing, a ``yes`` where Atoo
  would write ``TRUE`` -- and a changed row is rewritten in the file's
  own column order and newline style. Columns the page does not show
  are carried through from the original row.

Everything here is text in, text out. Whether the file changed on disk
since the page read it, which file a slot means, and whether the page
asking is stale are the web server's to check (`webui`), before it gets
here.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass

from atoo import sheet_csv
from atoo.input_list import ALL_COLUMNS


class EditError(ValueError):
    """An edit that cannot be applied to the text as it is -- a row that
    is not there any more. Carries a message for a person."""


def newline_of(text: str) -> str:
    """The file's own line ending: ``\\r\\n`` when most of its line breaks
    are, else ``\\n``. A file with no line break at all is ``\\n``."""
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    return "\r\n" if crlf > lf else "\n"


def _content(line: str) -> str:
    """A line without its terminator, whatever the terminator is."""
    parts = line.splitlines()
    return parts[0] if parts else ""


def _terminator(line: str) -> str:
    return line[len(_content(line)):]


def replace_text(text: str, new_text: str) -> tuple[str, bool]:
    """The whole file replaced by ``new_text`` -- a Save on step 01 or 03,
    whose one editor is the file (no sections view).

    The editor is the file, so there is nothing to splice: what it says is
    what is written. Two things are still kept from the file on disk:
    its line ending (a browser textarea hands back ``\\n`` whatever the
    file used, and a CRLF file stays CRLF), and the file itself when the
    editor says the same thing -- an unchanged save writes nothing.

    Returns the new text and whether it differs from ``text``.
    """
    nl = newline_of(text)
    out = new_text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", nl)
    return (text, False) if out == text else (out, True)


# ---------------------------------------------------------------------------
# The input list
# ---------------------------------------------------------------------------



@dataclass(frozen=True)
class Record:
    """One CSV record as written: ``raw`` is its text without the line
    break that ends it (a quoted field may hold line breaks of its own),
    ``end`` that line break plus any blank lines after it, ``values`` its
    fields by column name."""
    raw: str
    end: str
    values: dict


def _pairs(text: str) -> list[tuple[str, str, list]]:
    """``text`` cut into ``(record, terminator, fields)``, as the engine
    reads it (`sheet_csv.scan`: Python's `csv`). Blank lines
    ride on the terminator of the record before them, so every byte is
    somewhere and a blank line is never a row."""
    out: list[tuple[str, str, list]] = []
    for record in sheet_csv.scan(text):
        if not record.fields and record.raw == "" and out:
            raw, end, fields = out[-1]
            out[-1] = (raw, end + record.end, fields)
            continue
        out.append((record.raw, record.end, record.fields))
    return out


def read_records(text: str) -> tuple[list[str], list[Record], str]:
    """The header, the data records and the header's own line break --
    leniently: a file that `input_list.parse_input_list` refuses still
    reads here, so the page can show it and the operator can fix the row
    the finding names. The records are the ones the engine reads, one for
    one (`sheet_csv`)."""
    pairs = _pairs(text)
    if not pairs:
        return [], [], "\n"
    _header_raw, header_end, header_fields = pairs[0]
    header = [sheet_csv.header_name(name) for name in header_fields]
    records = []
    for raw, end, fields in pairs[1:]:
        values = {column: (fields[i] if i < len(fields) else "") for i, column in enumerate(header)}
        records.append(Record(raw, end, values))
    return header, records, header_end


def phantom_value(raw: str) -> "bool | None":
    """What an input list's phantom cell says: True, False, or None for a
    spelling `input_list` would refuse."""
    return sheet_csv.parse_bool(raw)


def _format_row(values: list[str]) -> str:
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="").writerow([sheet_csv.cell_out(v) for v in values])
    return buffer.getvalue()


def splice_input_list(text: str, rows: list[dict], *, record_count: "int | None" = None
                      ) -> tuple[str, dict]:
    """``text`` with its data rows replaced by ``rows``, touching only the
    rows that changed.

    ``rows`` is the page's table, in order: ``{"line": i, "values":
    {...}}`` for a row that was record ``i`` of the file (0-based, header
    excluded), ``{"line": None, "values": {...}}`` for a new one.
    ``values`` holds the canonical columns as strings; a column the page
    did not send keeps what the file had. A row whose values are what
    the file already says keeps its exact text. A record no row names is
    removed.

    ``values`` may hold any column of `input_list.ALL_COLUMNS`, the one
    definition of the file's columns. A value for one the
    header does not have adds that column at its place in that order
    (every row then gains a field); the header's own order is otherwise
    kept. The returned summary says what happened: ``{"changed": [...],
    "added": n, "removed": n, "columns_added": [...]}``.

    ``record_count`` is how many records the page read: a
    record no row names is removed only when the page saw it, so a Save
    whose count is not the file's refuses and writes nothing.
    """
    header, _records, _end = read_records(text)
    if not header:
        raise EditError("the input list has no header row -- it is empty")
    return splice_rows(text, list(rows or []), set(ALL_COLUMNS), order=ALL_COLUMNS,
                       name="input.csv", record_count=record_count)


def splice_bus_sheet(text: "str | None", rows: list[dict], *,
                     record_count: "int | None" = None) -> tuple[str, dict]:
    """`busses.csv` with its rows replaced by ``rows``, as `splice_input_list`
    does for the input list: an untouched row keeps its exact text, a changed
    one is rewritten in the file's own column order, a column the page sends
    that the header lacks is added at the end. With no file yet (``text``
    None or empty: a built show's first Save in step 04), a new one is made
    with the sheet's own header (`sheets.BUS_COLUMNS`), holding the rows sent."""
    from atoo.sheets import BUS_COLUMNS

    if not (text or "").strip():
        text = ",".join(BUS_COLUMNS) + "\n"
    header, _records, _end = read_records(text)
    if not header:
        raise EditError("busses.csv has no header row -- it is empty")
    return splice_rows(text, rows, set(BUS_COLUMNS) | set(header), name="busses.csv",
                       record_count=record_count)


def splice_sheet(text: "str | None", table: list[dict], columns: tuple, *,
                 name: str) -> str:
    """`outputs.csv` or `user.csv` with its rows replaced by ``table``, as the
    bus sheet is spliced: ``{"line": i, "values": {...}}`` for
    record ``i`` of the file (``{}`` keeps it to the byte), ``{"line": None,
    ...}`` for a new row; a record no entry names goes. ``values`` are keyed by
    the sheet's own lower-case ``columns`` and written under the header's own
    spelling, so a BOM, CRLF, a column the sheet does not know and an
    untouched row's quoting all stay as they were. With no file (``text``
    None or blank), one is made with ``columns`` as its header. Raises
    `EditError` for a file with a cell `csv` cannot read, naming the line."""
    if not (text or "").strip():
        text = ",".join(columns) + "\n"
    header, _records, _end = read_records(text)
    spelled = {column.strip().lower(): column for column in header}
    rows = [{"line": entry.get("line"),
             "values": {spelled.get(c, c): v for c, v in (entry.get("values") or {}).items()}}
            for entry in table]
    new_text, _summary = splice_rows(text, rows, set(columns) | set(header), name=name)
    return new_text


def splice_rows(text: str, rows: list[dict], known: set, *, order: "tuple | None" = None,
                name: str = "the sheet", record_count: "int | None" = None
                ) -> tuple[str, dict]:
    """The splice both sheets share: ``rows`` are the page's table in order,
    ``{"line": i | None, "values": {...}}``; ``known`` the columns a row may
    write; ``order`` the columns' own order, which an added column takes its
    place in (after the last column of the header that comes before it).
    Without it an added column goes at the end.

    Nothing is written unless every record is accounted for:
    a file with a cell `csv` cannot read is refused, naming the line
    (`sheet_csv.check`), and so is a page whose ``record_count`` is not the
    number of records the file has -- a record no row names is removed, so
    the page must have seen it."""
    problem = sheet_csv.check(text, name)
    if problem:
        raise EditError(problem.rstrip("."))
    nl = newline_of(text)
    header, records, header_end = read_records(text)
    if record_count is not None and record_count != len(records):
        raise EditError(
            f"the page read {record_count} row(s) of {name}, but the file has {len(records)}, "
            "so saving would remove rows the page never showed -- reload the page and make "
            "the change again")
    columns_added = []
    for row in rows:
        for column, value in (row.get("values") or {}).items():
            if column in known and column not in header \
                    and column not in columns_added and (value or "").strip():
                columns_added.append(column)
    # An added column goes at its place in the file's own order (`order`):
    # `order` first, a `preset` beside `phantom`. Adding a column rewrites
    # every row anyway, so its place costs nothing more.
    new_header = list(header)
    for column in columns_added:
        if order is None or column not in order:
            new_header.append(column)
            continue
        rank = order.index(column)
        before = [i for i, c in enumerate(new_header) if c in order and order.index(c) < rank]
        new_header.insert(before[-1] + 1 if before else 0, column)

    out_rows: list[tuple[str, str]] = []  # (record text, its own terminator or "")
    changed, added, used, order = [], 0, set(), []
    for position, row in enumerate(rows or []):
        line = row.get("line")
        sent = {k: ("" if v is None else str(v)) for k, v in (row.get("values") or {}).items()
                if k in known}
        if line is not None:
            try:
                line = int(line)
            except (TypeError, ValueError):
                raise EditError(f"row {position + 1} names no usable line: {row.get('line')!r}")
            if line < 0 or line >= len(records):
                raise EditError(f"row {position + 1} names record {line}, which the file does "
                                "not have any more -- reload it")
            if line in used:
                raise EditError(f"record {line} appears twice in the table")
            used.add(line)
            order.append(line)
            record = records[line]
            merged = dict(record.values)
            merged.update({k: v for k, v in sent.items() if k in header or v.strip()})
            same = all(merged.get(c, "") == record.values.get(c, "") for c in new_header)
            if same and not columns_added:
                out_rows.append((record.raw, record.end))
                continue
            out_rows.append((_format_row([merged.get(c, "") for c in new_header]),
                             record.end))
            if not same:
                changed.append(merged.get("name") or merged.get("bus") or f"row {position + 1}")
        else:
            out_rows.append((_format_row([sent.get(c, "") for c in new_header]), ""))
            added += 1
    removed = len(records) - len(used)
    moved = order != sorted(order)

    head = _pairs(text)[0][0]
    if columns_added:
        # The rebuilt header keeps the file's byte-order mark: Excel needs it
        # to reopen the sheet without garbling accents.
        head = ("\ufeff" if text.startswith("\ufeff") else "") + _format_row(new_header)
    entries = [(head, header_end)] + out_rows
    pieces = []
    for raw, end in entries:
        pieces.append(raw)
        pieces.append(end if end else nl)
    result = "".join(pieces)
    # The file ends the way it ended: with a line break, or without one.
    ended = text[-1:] in ("\n", "\r")
    if not ended:
        for term in ("\r\n", "\n", "\r"):
            if result.endswith(term):
                result = result[:-len(term)]
                break
    if not (changed or added or removed or columns_added or moved):
        # Nothing the page sent differs from the file: the file as it is,
        # to the byte, whatever the reassembly above made of it.
        result = text
    return result, {"changed": changed, "added": added, "removed": removed,
                    "columns_added": columns_added}
