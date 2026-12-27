"""Build Changes: the conventions applied to the rows the sheets saved, and to
nothing else.

There are three ways to compile a show's sheets into `plan.json`: **Save**
(the sheets laid on in code, no model), **Build Changes** (this module) and
**Rebuild Plan** (from scratch). A Save that places a new row -- a channel
from `input.csv`, a bus, Main or Matrix from `busses.csv` -- patches and
names it and nothing else, and marks it in its provenance as *added from
the sheet*: **saved, not built**. Build Changes works those rows, so an
engineer can Save at the desk with no model and build the new rows later
with one.

## It is a Patch

The rows are put to the Patch engine as the change (`change_words`): one
model call compiles them, with the conventions and `instructions.md`, into
a change set that edits each saved row by name (`patch.compile_change`),
and the change set is merged onto the plan (`patch.merge_change`). Nothing
is read from the desk: Build Changes writes `plan.json` and the sheets, and
Apply's own preview writes the desk afterwards. So it works at home.

## What it may change, and what it refuses

Everything is judged by comparing the plan with the merged one
(`plan_diff.compare`, so a strip that moved shows as moved):

* the saved rows themselves change as the conventions say (*what your
  conventions add*);
* an object outside them may **gain** something -- a send into a bus, a
  member in a DCA or mute group, a new DCA the conventions name. That is
  *spillover*: shown, not refused;
* an object outside them that would **move** (renumbered, re-patched,
  taken out) or have a value **changed** refuses the whole change. Build
  Changes never rebuilds a row the engineer did not save. The refusal names
  the object and the strips that would go with it, and the two ways out:
  fill the cell and Save, or Rebuild Plan.

## What it writes

Keeping it is `promote.keeping` and `promote.write`, the same writer as
Patch's *Keep this in the show*: the sheet cells that must follow (a filled
`sources` cell gains the new sends), `plan.json`, and the plan it replaces
kept as `plan.previous.json` for **Back out**. A **blank cell
stays blank** (`fill_blanks=False`): the value is the plan's, said at INFO,
and a later rebuild decides it again. The rows it built are marked so in
their provenance, and are no longer saved, not built.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from pathlib import Path

from atoo import patch, plan_diff, promote, verify_plan
from atoo.amend import ChangeKind
from atoo.input_list import format_socket

#: A Save's provenance for a row it placed (`sheets._add_input`,
#: `sheets._new_object`): `added from input.csv (row 27)`. Anything after it
#: -- `BUILT` -- means a build has worked the row since.
SAVED = re.compile(r"^added from (?P<sheet>[\w.]+) \((?P<where>.*)\)$")
BUILT = "built by Build Changes"
#: Where a Save records the rows it edited (`save.write_plan_update`):
#: `{"channels:ch:12": {"sheet", "row", "cells"}, "busses:VOCALS": ...}`.
EDITS_KEY = "sheet_edits"

_SECTION_WORDS = {"channels": "channel", "busses": "bus", "outputs": "output"}
_GROUP_CELLS = {"dcas": "dca", "mute_groups": "mute_group"}


#: The model a Build Changes compiles with: None is `ai_provider.
#: provider_from_env`, keyed to the show. Tests put a scripted provider here.
provider_factory = None


class BuildChangesError(RuntimeError):
    """Nothing to build, or a show Build Changes cannot work on."""


@dataclass
class SavedRow:
    """One row a Save placed or edited that no build has worked yet."""

    collection: str          # channels | busses | outputs
    slot: tuple              # as `plan_diff` names it: ("ch", 27), ("bus", 7)
    label: str               # "CH 27 Choir 1", "BUS 7 Choir Wedge"
    name: str
    sheet: str               # the sheet the Save read it from
    says: str                # what the sheet gave it, in a few words
    #: The cells a Save edited on a row that was already built (empty for a
    #: row a Save placed).
    edited: list = field(default_factory=list)
    #: The `meta.sheet_edits` key that marks it, when it was edited.
    edit_key: str = ""

    @property
    def placed(self) -> bool:
        return not self.edited

    def to_dict(self) -> dict:
        return {"collection": self.collection, "slot": list(self.slot), "label": self.label,
                "name": self.name, "sheet": self.sheet, "says": self.says,
                "edited": list(self.edited)}


def _provenance(entry: dict, collection: str) -> str:
    value = entry.get("provenance")
    if collection == "channels" and isinstance(value, dict):
        value = value.get("channel")
    return value if isinstance(value, str) else ""


def _channel_says(ch: dict) -> str:
    patch_ = ch.get("patch")
    sockets = list((patch_ or {}).get("sockets") or []) if isinstance(patch_, dict) else []
    bits = [" + ".join(format_socket(patch_["group"], s) for s in sockets)
            if sockets and patch_.get("group") else "no patch"]
    if isinstance(ch.get("source"), dict) and ch["source"].get("stereo"):
        bits.append("stereo")
    missing = [word for word, have in (
        ("preset", (ch.get("processing") or {}).get("preset")), ("color", ch.get("color")),
        ("DCA", ch.get("dca")), ("mute group", ch.get("mute_group")),
        ("sends", ch.get("bus_sends"))) if not have]
    if missing:
        bits.append("no " + ", ".join(missing) + " yet")
    return "; ".join(bits)


def _named_says(entry: dict) -> str:
    bits = []
    if entry.get("mono") is not None:
        bits.append("mono" if entry["mono"] else "stereo")
    if entry.get("role"):
        bits.append(str(entry["role"]))
    missing = [w for w, have in (("color", entry.get("color")),
                                 ("description", entry.get("description"))) if not have]
    if missing:
        bits.append("no " + ", ".join(missing) + " yet")
    return "; ".join(bits) or "named"


def _edits(plan: dict) -> dict:
    edits = (plan.get("meta") or {}).get(EDITS_KEY) if isinstance(plan.get("meta"), dict) else None
    return edits if isinstance(edits, dict) else {}


def saved_rows(plan: dict) -> list[SavedRow]:
    """Every row a Save placed (its provenance says `added from` a sheet) or
    edited (`meta.sheet_edits`) that no build has worked yet, in desk
    order: channels, then busses, then Mains and Matrices."""
    rows: list[SavedRow] = []
    plan = plan if isinstance(plan, dict) else {}
    edits = _edits(plan)
    for ch in plan.get("channels") or []:
        if not isinstance(ch, dict):
            continue
        bank = ch.get("bank") if ch.get("bank") in ("ch", "aux") else "ch"
        number = ch.get("channel")
        key = f"channels:{bank}:{number}"
        found = SAVED.match(_provenance(ch, "channels"))
        edit = edits.get(key) if isinstance(edits.get(key), dict) else None
        if not found and not edit:
            continue
        name = str(ch.get("name") or "")
        cells = [] if found else list(edit.get("cells") or [])
        says = _channel_says(ch) if found else f"{', '.join(cells)} edited"
        rows.append(SavedRow("channels", (bank, number),
                             f"{plan_diff._WORDS[bank]} {number} {name}".strip(), name,
                             found["sheet"] if found else str(edit.get("sheet")), says, cells,
                             key if edit else ""))
    for collection in ("busses", "outputs"):
        block = plan.get(collection)
        if not isinstance(block, dict):
            continue
        for name, entry in block.items():
            if not isinstance(entry, dict):
                continue
            key = f"{collection}:{name}"
            found = SAVED.match(_provenance(entry, collection))
            edit = edits.get(key) if isinstance(edits.get(key), dict) else None
            if not found and not edit:
                continue
            kind = "bus" if collection == "busses" else str(entry.get("kind") or "output")
            number = entry.get("index")
            cells = [] if found else list(edit.get("cells") or [])
            says = _named_says(entry) if found else f"{', '.join(cells)} edited"
            rows.append(SavedRow(collection, (kind, number),
                                 f"{plan_diff._WORDS.get(kind, kind.upper())} {number} {name}",
                                 str(name), found["sheet"] if found else str(edit.get("sheet")),
                                 says, cells, key if edit else ""))
    return rows


def change_words(rows: list[SavedRow], filled: "dict | None" = None) -> str:
    """The rows, put to the Patch engine as the change. `filled` is each
    row's filled sheet cells by label (`filled_cells`): what the sheet
    says wins, and the conventions decide only what it leaves open."""
    filled = filled or {}
    lines = ["Build these rows. A Save put them in the plan from the sheets, and no build has "
             "worked them since:"]
    for row in rows:
        what = (f"placed from {row.sheet}: patched and named, nothing else ({row.says})"
                if row.placed else
                f"edited in {row.sheet} ({', '.join(row.edited)} changed): its other values "
                "are from an earlier build and may no longer fit")
        line = f'- {row.label}: the {_SECTION_WORDS[row.collection]} "{row.name}", {what}'
        cells = filled.get(row.label)
        if cells:
            line += "; the sheet states " + ", ".join(f"{c} {v!r}" for c, v in cells.items())
        lines.append(line)
    lines += [
        "",
        "Apply the engineer's conventions and instructions.md to these objects, and to "
        "nothing else. Each one is already in the plan: edit it with a `modify` entry that "
        "names it and sets the fields the conventions imply for it -- for a channel its "
        "color, preset, high-pass and other processing, DCAs, mute groups, sends to busses "
        "and routes; for a bus, Main or Matrix its color and description. What the sheet "
        "states for a row stays as it is, and so do its strip number, socket and name. Do not "
        "drop, rename, renumber or re-patch any other object, and do not change any of its "
        "values; a DCA or mute group the conventions name that the plan does not have yet may "
        "be added. Say in `notes` which line of the conventions each choice comes from.",
    ]
    return "\n".join(lines)


def compile_rows(plan: dict, rows: list[SavedRow], *, provider, console_model: str,
                 conventions: str | None = None, conventions_name: str | None = None,
                 instructions: str | None = None, instructions_name: str | None = None,
                 infos: list[str] | None = None, filled: "dict | None" = None
                 ) -> tuple[dict, str]:
    """`(change set, the words it was compiled from)`, by one model call
    (and one repair, for a provider that repairs replies)."""
    if not rows:
        raise BuildChangesError("no row is saved, not built: every row on the sheets has been "
                                "built")
    text = change_words(rows, filled)
    change_set = patch.compile_change(
        text, plan, provider=provider, console_model=console_model, conventions=conventions,
        conventions_name=conventions_name, instructions=instructions,
        instructions_name=instructions_name, infos=infos)
    return change_set, text


# ---------------------------------------------------------------------------
# The preview: four parts, or a refusal
# ---------------------------------------------------------------------------

@dataclass
class Preview:
    rows: list[SavedRow]
    #: Part 2: `[{"labels": [...], "values": [text, ...]}]`, rows that gained
    #: the same values grouped.
    added: list[dict] = field(default_factory=list)
    #: Part 3: `[{"label", "text"}]` for each object outside the rows that
    #: gains something.
    spillover: list[dict] = field(default_factory=list)
    #: Why the change is refused; empty when it can be kept.
    refusals: list[str] = field(default_factory=list)
    #: The two ways out of a refusal, in words.
    ways_out: list[str] = field(default_factory=list)
    #: The conventions' reasons (the change set's notes) and the merge's INFOs.
    notes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    #: Part 4: what keeping it writes.
    plan_lines: list[str] = field(default_factory=list)
    sheet_lines: dict = field(default_factory=dict)
    plan_only: list[str] = field(default_factory=list)
    preflight: dict = field(default_factory=dict)
    #: What `promote.write` writes, when not refused.
    keeping: "promote.Keeping | None" = None
    #: The sheets whose record moves on at Keep, the rows built being all
    #: they changed since the plan took them in (`_left_stale`).
    refresh: list = field(default_factory=list)
    #: Why the plan still reads Stale after Keep, when it does.
    stale_reason: str = ""

    @property
    def refused(self) -> bool:
        return bool(self.refusals)

    def to_dict(self) -> dict:
        return {"rows": [r.to_dict() for r in self.rows], "added": self.added,
                "spillover": self.spillover, "refused": self.refused,
                "refusals": self.refusals, "ways_out": self.ways_out, "notes": self.notes,
                "warnings": self.warnings, "plan": self.plan_lines,
                "sheets": self.sheet_lines, "plan_only": self.plan_only,
                "preflight": self.preflight, "stale_reason": self.stale_reason}


def _is_addition(value: plan_diff.ValueChange) -> bool:
    """An object gaining something -- a send or a route it had not, a
    member in a list -- rather than having a value set, changed or taken
    away. A value set where there was none (a color on a strip that had
    none) is a rewrite of that strip, not an addition."""
    old, new = value.old, value.new
    if value.path.endswith("]"):
        return old is plan_diff._MISSING and new is not plan_diff._MISSING
    if isinstance(new, tuple):
        return set(old if isinstance(old, tuple) else ()) <= set(new)
    return False


def _carriers(plan: dict, collection: str, name: str) -> list[str]:
    """The strips on a bus, DCA or mute group: the names of the channels
    (and busses and outputs) that send to it or carry its tag."""
    out = []
    for strips in plan_diff._strips(plan).values():
        for strip in strips:
            if (collection, name) in strip.refs:
                out.append(strip.name or strip.label)
    return out


def _way_out(change: plan_diff.StripChange) -> str:
    if change.collection in _GROUP_CELLS:
        cell = _GROUP_CELLS[change.collection]
        name = change.label.split(" ", 2)[-1]
        where = f" on {change.moved_from}" if change.moved_from else ""
        return (f"To keep {name!r}{where}: fill the saved rows' {cell} cells with {name} and "
                "Save, then Build Changes again.")
    return (f"To leave {change.label} as it is: fill the saved rows' cells with what you want "
            "and Save, then Build Changes again.")


def judge(plan: dict, merged: dict, rows: list[SavedRow]) -> Preview:
    """Parts 1-3 of the preview, and the refusals, from the plan and the
    merged one."""
    preview = Preview(rows=list(rows))
    saved = {(r.collection, tuple(r.slot)) for r in rows}
    changes = plan_diff.compare(plan, merged).strips
    by_values: dict[tuple, list[str]] = {}
    gained: dict[tuple, list[str]] = {}
    for change in changes:
        slot = tuple(change.slot) if change.slot else None
        if (change.collection, slot) in saved and change.kind == plan_diff.CHANGED \
                and not change.moved_from:
            texts = tuple(_plain(v.text()) for v in change.values)
            by_values.setdefault(texts, []).append(change.label)
            for v in change.values:
                for collection, name, sign in _targets(v):
                    gained.setdefault((collection, name), []).append(
                        sign + (change.label.split(" ", 2)[-1] if change.collection == "channels"
                                else change.label))
            continue
        if change.kind == plan_diff.ADDED:
            preview.spillover.append({"label": change.label, "text": "added"})
            continue
        if change.kind == plan_diff.REMOVED:
            preview.refusals.append(f"{change.label} would be taken out. None of the rows you "
                                    "saved is it.")
            preview.ways_out.append(_way_out(change))
            continue
        if change.moved_from:
            name = change.label.split(" ", 2)[-1]
            carried = _carriers(plan, change.collection, name)
            with_ = (f", and with it the {len(carried)} strip{'s' if len(carried) != 1 else ''} "
                     f"on it ({', '.join(carried)})" if carried else "")
            preview.refusals.append(
                f"The conventions would move {change.label.split(' ', 2)[-1]!r} from "
                f"{change.moved_from} to {plan_diff._WORDS.get(slot[0], str(slot[0]).upper())} "
                f"{slot[1]}{with_}. None of them is on a row you saved.")
            preview.ways_out.append(_way_out(change))
            continue
        rewrites = [v for v in change.values if not _is_addition(v)]
        if rewrites:
            preview.refusals.append(
                f"{change.label} would change: {'; '.join(v.text() for v in rewrites)}. It is "
                "not a row you saved, and Build Changes never rebuilds one you did not.")
            preview.ways_out.append(_way_out(change))
            continue
        preview.spillover.append({"label": change.label,
                                  "text": "; ".join(_plain(v.text()) for v in change.values)})
    for texts, labels in by_values.items():
        preview.added.append({"labels": labels, "values": list(texts)})
    # Into what the saved rows now send or belong to: a bus's sources, a
    # DCA's or mute group's members (not stored on the object itself).
    new_strips = plan_diff._strips(merged)
    old_strips = plan_diff._strips(plan)
    for (collection, name), members in gained.items():
        target = next((s for s in new_strips.get(collection, []) + old_strips.get(collection, [])
                       if s.name == name), None)
        label = target.label if target else name
        word = "sources" if collection == "busses" else "members"
        parts = [f"{sign} {', '.join(m[1:] for m in members if m[0] == sign)}"
                 for sign in ("+", "-") if any(m[0] == sign for m in members)]
        text = f"{word} {'; '.join(parts)}"
        found = next((item for item in preview.spillover if item["label"] == label), None)
        if found is None:
            preview.spillover.append({"label": label, "text": text})
        elif found["text"] == "added":
            found["text"] = f"added; {text}"
    preview.ways_out = list(dict.fromkeys(preview.ways_out))
    if preview.refusals:
        preview.ways_out.append("To change it as the conventions say: Rebuild Plan.")
    return preview


def _plain(text: str) -> str:
    """A value the row did not have, said as itself: `HPF 120 Hz`, not
    `HPF (unset) -> 120 Hz`; `send to VOCALS added (post)`, not `(post,
    (unset) dB)`."""
    text = re.sub(r" \((?:unset|none)\) -> ", " ", text)
    return re.sub(r", \(unset\)(?: dB)?", "", text)


def _targets(value: plan_diff.ValueChange) -> list[tuple[str, str, str]]:
    """The busses, DCAs and mute groups a worked row's new value puts it on
    (`+`) or takes it off (`-`)."""
    found = re.match(r"^bus_sends\[(?P<bus>[^\]]+)\]$", value.path)
    if found and (value.old is plan_diff._MISSING) != (value.new is plan_diff._MISSING):
        return [("busses", found["bus"], "+" if value.old is plan_diff._MISSING else "-")]
    if value.path in ("dca", "mute_group"):
        old = set(value.old) if isinstance(value.old, tuple) else set()
        new = set(value.new) if isinstance(value.new, tuple) else set()
        section = "dcas" if value.path == "dca" else "mute_groups"
        return ([(section, x, "+") for x in sorted(new - old)]
                + [(section, x, "-") for x in sorted(old - new)])
    return []


def mark_built(plan: dict, rows: list[SavedRow]) -> None:
    """The rows Build Changes worked are no longer saved, not built: their
    provenance says so (in place)."""
    saved = {(r.collection, tuple(r.slot)) for r in rows}
    for ch in plan.get("channels") or []:
        if not isinstance(ch, dict):
            continue
        bank = ch.get("bank") if ch.get("bank") in ("ch", "aux") else "ch"
        if ("channels", (bank, ch.get("channel"))) in saved:
            prov = ch.setdefault("provenance", {})
            if isinstance(prov, dict) and SAVED.match(str(prov.get("channel") or "")):
                prov["channel"] = f"{prov['channel']}; {BUILT}"
    for collection in ("busses", "outputs"):
        for entry in (plan.get(collection) or {}).values():
            if not isinstance(entry, dict):
                continue
            kind = "bus" if collection == "busses" else str(entry.get("kind") or "output")
            if (collection, (kind, entry.get("index"))) in saved \
                    and SAVED.match(str(entry.get("provenance") or "")):
                entry["provenance"] = f"{entry['provenance']}; {BUILT}"
    edits = _edits(plan)
    for row in rows:
        edits.pop(row.edit_key, None)
    if not edits and isinstance(plan.get("meta"), dict):
        plan["meta"].pop(EDITS_KEY, None)


# ---------------------------------------------------------------------------
# What the sheet says wins
# ---------------------------------------------------------------------------

#: The input-list cells a channel's plan holds, and where.
_CHANNEL_CELLS = ("name", "patch", "dca", "mute_group", "phantom", "preset")
#: The bus-sheet cells a bus's, Main's or Matrix's plan holds, and the field.
_BUS_CELLS = {"role": ("role",), "width": ("mono",), "outputs": ("destination", "destinations"),
              "dca": ("dca",), "mute_group": ("mute_group",)}


def filled_cells(show_dir: str | Path, plan: dict, rows: list[SavedRow]) -> dict:
    """`{row label: {cell: value}}`: the cells each row's sheet fills. They
    are the engineer's statement, and the conventions decide only the cells
    left blank."""
    from atoo import input_list, sheets, source_edit

    directory = Path(show_dir)
    out: dict = {}
    try:
        inputs = input_list.parse_input_list(
            (directory / "input.csv").read_text(encoding="utf-8"))
    except (OSError, input_list.InputListError):
        inputs = []
    try:
        records = source_edit.read_records(
            (directory / "busses.csv").read_text(encoding="utf-8"))[1]
    except (OSError, source_edit.EditError):
        records = []
    channels = {(c.get("bank") or "ch", c.get("channel")): c
                for c in plan.get("channels") or [] if isinstance(c, dict)}
    # Each bus's filled `sources` cell, as the names it states (a channel's
    # name or an input-list category).
    sources = {}
    for record in records:
        cell = (record.values.get("sources") or "").strip()
        if cell and (record.values.get("name") or "").strip():
            sources[record.values["name"].strip()] = {
                _fold(x) for x in cell.split(input_list.LIST_SEPARATOR) if x.strip()}
    for row in rows:
        cells: dict = {}
        if row.collection == "channels" and tuple(row.slot) in channels:
            fed = input_list.rows_feeding(channels[tuple(row.slot)], inputs)
            if fed:
                first = fed[0]
                values = {"name": first.name, "patch": "OFF" if first.unpatched else first.patch,
                          "dca": input_list.LIST_SEPARATOR.join(first.dca or []),
                          "mute_group": input_list.LIST_SEPARATOR.join(first.mute_group or []),
                          "phantom": "TRUE" if first.phantom else "FALSE",
                          "preset": first.preset}
                cells = {c: values[c] for c in _CHANNEL_CELLS if values[c]}
                names = {_fold(first.name), _fold(first.category), _fold(row.name)}
                stated = [bus for bus, said in sources.items() if names & said]
                if stated:
                    cells["sends"] = input_list.LIST_SEPARATOR.join(stated)
        elif row.collection in ("busses", "outputs"):
            for record in records:
                if sheets.parse_label(record.values.get("bus")) == tuple(row.slot):
                    cells = {c: record.values[c].strip() for c in _BUS_CELLS
                             if (record.values.get(c) or "").strip()}
                    break
        if cells:
            out[row.label] = cells
    return out


def _channel(plan: dict, slot) -> "dict | None":
    return next((c for c in plan.get("channels") or [] if isinstance(c, dict)
                 and (c.get("bank") or "ch", c.get("channel")) == tuple(slot)), None)


def _named(plan: dict, row: SavedRow) -> "dict | None":
    entry = (plan.get(row.collection) or {}).get(row.name)
    return entry if isinstance(entry, dict) else None


def hold_filled(plan: dict, merged: dict, rows: list[SavedRow], filled: dict) -> list[str]:
    """Put back, in `merged`, every value a row's filled cell states that
    the change set changed, and every send a worked channel had (a bus's
    filled `sources` cell made it). Returns what was put back, at INFO."""
    said: list[str] = []
    for row in rows:
        cells = filled.get(row.label) or {}
        if row.collection == "channels":
            was, now = _channel(plan, row.slot), _channel(merged, row.slot)
            if was is None or now is None:
                continue
            fields = {"name": ("name",), "patch": ("patch",), "dca": ("dca",),
                      "mute_group": ("mute_group",), "phantom": ("source", "phantom")}
            for cell, path in fields.items():
                if cell not in cells:
                    continue
                old, new = _get(was, path), _get(now, path)
                if old != new:
                    _set(now, path, copy.deepcopy(old))
                    said.append(f"{row.label}: kept the sheet's {cell} ({cells[cell]}); the "
                                f"conventions would have made it {_words(new)}")
            if "preset" in cells and (now.get("processing") or {}).get("preset") != cells["preset"]:
                said.append(f"{row.label}: the sheet's preset is {cells['preset']!r}; the plan "
                            f"has {(now.get('processing') or {}).get('preset')!r} until a "
                            "rebuild reads it")
            sends = {s.get("bus") for s in now.get("bus_sends") or [] if isinstance(s, dict)}
            stated = set((cells.get("sends") or "").split(";")) - {""}
            for send in was.get("bus_sends") or []:
                if isinstance(send, dict) and send.get("bus") not in sends \
                        and send.get("bus") in stated:
                    now.setdefault("bus_sends", []).append(copy.deepcopy(send))
                    said.append(f"{row.label}: kept its send to {send.get('bus')}, which the "
                                f"{send.get('bus')} row's sources cell in {_SHEET_OF_SENDS} "
                                "states")
        else:
            was, now = _named(plan, row), _named(merged, row)
            if was is None or now is None:
                continue
            for cell, names in _BUS_CELLS.items():
                if cell not in cells:
                    continue
                for name in names:
                    if was.get(name) != now.get(name):
                        now[name] = copy.deepcopy(was.get(name))
                        said.append(f"{row.label}: kept the sheet's {cell} ({cells[cell]})")
    return list(dict.fromkeys(said))


_SHEET_OF_SENDS = "busses.csv"


def _fold(text) -> str:
    return " ".join(str(text or "").split()).casefold()


def _get(entry: dict, path: tuple):
    for key in path:
        entry = entry.get(key) if isinstance(entry, dict) else None
    return entry


def _set(entry: dict, path: tuple, value) -> None:
    for key in path[:-1]:
        entry = entry.setdefault(key, {})
    entry[path[-1]] = value


def _words(value) -> str:
    if isinstance(value, list):
        return "; ".join(str(v) for v in value) or "none"
    if isinstance(value, dict) and value.get("group"):
        return " + ".join(format_socket(value["group"], s) for s in value.get("sockets") or [])
    return repr(value)


def _left_stale(directory: Path, plan: dict, rows: list[SavedRow]) -> "str | None":
    """None when the rows built are all that `input.csv` changed since the
    plan last took it in -- so after Keep the plan says all of it, and its
    record moves on (it reads current). Otherwise why it stays Stale."""
    from atoo import conventions_ref, input_list

    path = directory / "input.csv"
    if not path.is_file():
        return None
    record = (plan.get("meta") or {}).get("input_list")
    if isinstance(record, dict) and record.get("sha256") == conventions_ref.file_sha256(path):
        return None
    text = record.get("text") if isinstance(record, dict) else None
    if not isinstance(text, str):
        return ("the plan does not hold the input list it last took in, so it cannot tell "
                "whether these rows are all that changed; Rebuild Plan reads it whole")
    try:
        old = input_list.parse_input_list(text, include_skipped=True)
        new = input_list.parse_input_list(path.read_text(encoding="utf-8"),
                                          include_skipped=True)
    except (OSError, input_list.InputListError):
        return "input.csv does not load as it stands"
    was = {_fold(r.name): r for r in old}
    now = {_fold(r.name): r for r in new}
    changed = {n for n in set(was) | set(now) if was.get(n) != now.get(n)}
    worked: set = set()
    channels = {(c.get("bank") or "ch", c.get("channel")): c
                for c in plan.get("channels") or [] if isinstance(c, dict)}
    for row in rows:
        if row.collection == "channels" and tuple(row.slot) in channels:
            worked |= {_fold(r.name) for r in input_list.rows_feeding(
                channels[tuple(row.slot)], new)}
            worked.add(_fold(row.name))
    other = sorted(changed - worked)
    if not other:
        return None
    names = ", ".join(now[n].name if n in now else was[n].name for n in other[:4])
    return (f"input.csv has other changes since the plan last took it in ({names}"
            f"{' and more' if len(other) > 4 else ''}), so the plan still reads Stale: Save "
            "or Build Changes those rows, or Rebuild Plan")


def label_for(rows: list[SavedRow]) -> str:
    n = len(rows)
    return f"Build Changes ({n} row{'s' if n != 1 else ''})"


def preview(show_dir: str | Path, plan: dict, rows: list[SavedRow], change_set: dict, *,
            text: str = "", presets=None, console_model: str | None = None) -> Preview:
    """The whole preview of one compiled Build Changes: merged, judged,
    and -- when nothing is refused -- what keeping it writes, verified as a
    Save is. Pure: nothing is written."""
    model = verify_plan.resolve_console_model(plan, console_model)
    merge = patch.merge_change(plan, change_set, occupancy=None, console_model=model,
                               presets=presets, text=text)
    held = hold_filled(plan, merge.plan, rows, filled_cells(show_dir, plan, rows))
    # Both plans in the one shape the merge leaves (what no row states,
    # decided as it decides it), so a decision is never taken for a change
    # to a row nobody saved -- as Keep compares them (`promote._normal`).
    result = judge(promote._normal(plan), promote._normal(merge.plan), rows)
    # The change set's own notes (the conventions' reasons) are among the
    # merge's INFOs, as "the model said: ...".
    result.notes = list(dict.fromkeys(merge.infos + held))
    result.warnings = list(merge.warnings)
    for change in merge.changes:
        if change.kind is ChangeKind.REFUSED:
            result.refusals.append(change.line())
        elif change.kind is ChangeKind.MODIFIED:
            result.warnings.append(change.line())
    if result.refused:
        return result
    try:
        kept = promote.keeping(show_dir, plan, merge.plan, label_for(rows), fill_blanks=False)
    except promote.PromoteError as exc:
        result.refusals.append(str(exc))
        result.ways_out = ["Fill the cell it names and Save, then Build Changes again.",
                           "To change it as the conventions say: Rebuild Plan."]
        return result
    mark_built(kept.kept, rows)
    result.keeping = kept
    reason = _left_stale(Path(show_dir), plan, rows)
    if reason is None:
        result.refresh = ["input.csv"]
    else:
        result.stale_reason = reason
    strips = plan_diff.compare(plan, kept.kept).strips
    added = [s.label for s in strips if s.kind == plan_diff.ADDED]
    changed = [s.label for s in strips if s.kind != plan_diff.ADDED]
    if added:
        result.plan_lines.append(f"{len(added)} added: {', '.join(added)}")
    if changed:
        result.plan_lines.append(f"{len(changed)} changed: {', '.join(changed)}")
    result.sheet_lines = {sheet: list(edit.said) for sheet, edit in kept.sheets.items()}
    result.plan_only = list(kept.plan_only)
    findings = verify_plan.verify_plan(kept.kept, console_model=model).findings
    counts = {"error": 0, "warning": 0, "info": 0}
    for finding in findings:
        sev = str(getattr(finding.severity, "value", finding.severity)).lower()
        counts[sev if sev in counts else "info"] += 1
    result.preflight = counts
    return result


def summary(result: Preview) -> str:
    """The preview in words, as `atoo build-changes` prints it."""
    lines = ["1. From the sheets:"]
    lines += [f"   {r.label}  {r.sheet}: {r.says}" for r in result.rows]
    lines.append("2. What your conventions add:")
    lines += [f"   {', '.join(g['labels'])}: {'; '.join(g['values'])}" for g in result.added] \
        or ["   nothing"]
    lines.append("3. Spillover, outside those rows:")
    lines += [f"   {s['label']}: {s['text']}" for s in result.spillover] or ["   nothing"]
    if result.refused:
        lines.append("\nREFUSED -- nothing is written:")
        lines += [f"  {r}" for r in result.refusals]
        lines += [f"  {w}" for w in result.ways_out]
    else:
        lines.append("   No strip is renumbered, no socket changes, and no row you did not "
                     "save is rebuilt.")
        lines.append("4. What keeping it writes:")
        lines += [f"   plan.json: {line}" for line in result.plan_lines]
        for sheet, said in result.sheet_lines.items():
            lines += [f"   {sheet}: {line}" for line in said]
        if result.plan_only:
            lines.append(f"   in plan.json only (the sheet's cell is blank): "
                         f"{len(result.plan_only)} field(s)")
        counts = result.preflight
        lines.append(f"   pre-flight: {counts.get('error', 0)} errors, "
                     f"{counts.get('warning', 0)} warnings, {counts.get('info', 0)} notes")
    if result.stale_reason:
        lines.append(f"  NOTE after Keep: {result.stale_reason}")
    for note in result.notes:
        lines.append(f"  NOTE {note}")
    for warning in result.warnings:
        lines.append(f"  WARNING {warning}")
    return "\n".join(lines)


def keep(show_dir: str | Path, result: Preview) -> tuple[list[str], list[str]]:
    """Write what the preview showed: the sheets, then `plan.json`, the plan
    it replaces kept as `plan.previous.json` (`promote.write`). Returns
    `(files written, what it changed in plan.json)`."""
    if result.refused or result.keeping is None:
        raise BuildChangesError("a refused Build Changes writes nothing")
    kept = copy.deepcopy(result.keeping)
    written = promote.write(show_dir, kept, refresh=result.refresh)
    return written, kept.plan_changes


__all__ = ["BUILT", "BuildChangesError", "EDITS_KEY", "Preview", "SAVED", "SavedRow",
           "change_words", "compile_rows", "filled_cells", "hold_filled", "judge", "keep",
           "label_for", "mark_built", "preview", "provider_factory", "saved_rows", "summary"]

