"""The input list, as a page to print.

Build's step 02 has a Print button that opens this page: one row per input
the next build makes, in the file's order, with the columns a person on
stage checks against the boxes -- Input (the band's `order` number), Name,
Stagebox, Type, Model, 48V, Patch and Notes, which wraps. A row skipped with
`-` in `order` is left out, since the build leaves it out too. The show's
name and the date head the page.

It is black on white whatever the app's theme, sized for a Letter or an A4
page, and the header row repeats on every printed page (`thead` is a table
header group). It reads `input.csv` as saved, so an unsaved edit in the
page is not on it: the button is locked while there is one.
"""
from __future__ import annotations

import datetime
import html

from atoo.input_list import InputRow

#: The printed columns, in order: (heading, CSS class).
COLUMNS = (
    ("Input", "c-input"), ("Name", "c-name"), ("Stagebox", "c-stagebox"),
    ("Type", "c-type"), ("Model", "c-model"), ("48V", "c-48v"), ("Patch", "c-patch"),
    ("Notes", "c-notes"),
)

_STYLE = """
@page { size: auto; margin: 12mm; }
:root { color-scheme: light; }
* { box-sizing: border-box; }
html, body { background: #fff; color: #000; margin: 0; }
body { font: 10pt/1.3 -apple-system, "Segoe UI", Helvetica, Arial, sans-serif; padding: 12mm; }
@media print { body { padding: 0; } .no-print { display: none; } }
header { display: flex; justify-content: space-between; align-items: baseline;
         border-bottom: 2px solid #000; margin-bottom: 4mm; padding-bottom: 1.5mm; }
h1 { font-size: 15pt; margin: 0; }
.date { font-size: 10pt; }
.note { font-size: 9pt; margin: 0 0 3mm; }
table { width: 100%; border-collapse: collapse; table-layout: fixed; }
thead { display: table-header-group; }
tr { break-inside: avoid; page-break-inside: avoid; }
th, td { border: 1px solid #000; padding: 1.2mm 1.5mm; text-align: left; vertical-align: top; }
th { background: #fff; font-weight: 700; font-size: 9pt; }
td { overflow-wrap: anywhere; }
.c-input { width: 6%; text-align: center; }
.c-name { width: 16%; }
.c-stagebox { width: 10%; }
.c-type { width: 9%; }
.c-model { width: 12%; }
.c-48v { width: 6%; text-align: center; }
.c-patch { width: 15%; overflow-wrap: normal; }
.c-notes { width: 26%; white-space: pre-wrap; }
.no-print { margin: 0 0 4mm; }
.no-print button { font: inherit; padding: 1mm 4mm; }
"""


def _cells(row: InputRow) -> tuple:
    patch = "OFF" if row.unpatched else row.patch
    return (row.order, row.name, row.stagebox, row.type, row.model,
            "48V" if row.phantom else "", patch, row.notes)


def printed_rows(rows: "list[InputRow]") -> "list[InputRow]":
    """The rows the page prints: every row but a skipped one, in order."""
    return [row for row in rows if not row.skipped]


def render(rows: "list[InputRow]", show_name: str, *, today: "datetime.date | None" = None,
           error: str = "") -> str:
    """The whole page, as HTML. `error` replaces the table when the list
    could not be read, so the page says why rather than printing nothing."""
    today = today or datetime.date.today()
    e = html.escape
    body = []
    if error:
        body.append(f'<p class="note">The input list could not be read: {e(error)}</p>')
    else:
        kept = printed_rows(rows)
        skipped = len(rows) - len(kept)
        if skipped:
            body.append(f'<p class="note">{len(kept)} inputs; {skipped} skipped row'
                        f'{"" if skipped == 1 else "s"} (<code>-</code> in Order) left out.</p>')
        head = "".join(f'<th class="{cls}">{e(label)}</th>' for label, cls in COLUMNS)
        lines = []
        for row in kept:
            tds = "".join(f'<td class="{cls}">{e(str(value))}</td>'
                          for (_, cls), value in zip(COLUMNS, _cells(row)))
            lines.append(f"<tr>{tds}</tr>")
        body.append(f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(lines)}</tbody></table>")
    title = f"{show_name} -- input list" if show_name else "Input list"
    return (
        "<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{e(title)}</title><style>{_STYLE}</style></head><body>"
        '<p class="no-print"><button type="button" onclick="window.print()">Print</button></p>'
        f'<header><h1>{e(show_name or "Input list")}</h1>'
        f'<span class="date">Input list · {e(f"{today.day} {today:%B %Y}")}</span></header>'
        + "".join(body) + "</body></html>\n"
    )
