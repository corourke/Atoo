"""Keep a change in the show for good: `atoo patch --promote`, and the
page's **Keep this in the show**.

A change typed at the desk is written to the desk only. Keeping it makes it
part of the show: **plan.json and each sheet it touches come to say what the
change did**, so the next Apply writes it and a rebuild keeps it (a build
lays the sheets back over the plan it makes). It is offered for a change
written to a desk (from its journal entry: the plan it was made from and the
plan it left) and for a standing Patch preview (the same two plans, from the
review).

## What it writes

The plan the change was made from and the plan it leaves are compared
object by object (`changed_fields`), after both are put in the one shape
`patch` merges in, so an old spelling or a width the merge settled is never
taken for the change. Then:

* **The sheets** are brought to say it, row by row, touching only the rows
  the change touched (`source_edit`'s splice: an untouched row keeps its
  exact text):
  * `input.csv`: a row for each input the change added (on the strip it
    went to, from the socket it is on), a dropped channel's rows taken out,
    and a running channel's name, `patch` (`OFF` when the change unpatched
    it), strip, phantom, DCAs and mute groups as the change left them;
  * `busses.csv`: each filled cell of a bus, Main or Matrix the change
    touched (a blank cell means "the plan's" and stays blank), a row for one
    it added, and `OFF` in the name of one it took out;
  * `outputs.csv`: each socket whose source changed (`outputs_sheet.
    follow_plan`), a socket taken off losing its row;
  * `user.csv`: each user signal or patch the change set.
* **plan.json** gets the sheets laid on by the same overlay a Save in
  Build's step 04 uses (`sheets`, `outputs_sheet`, `user_sheet`), verified as
  a Save is: what cannot physically work is refused, naming the cell, and
  nothing is written. **A field no edited row says** is put into plan.json
  directly and said at INFO, marked "in plan.json only": one no sheet holds
  (a high-pass, a fader, an insert), and one a sheet leaves to the plan (a
  strip renamed while its input keeps its name, a send taken off a bus
  whose `sources` cell is blank). What the sheets say is what laying them on
  changed (`_laid_on`), not which sheets the show has. A
  rebuild works such a field out again from the input list and conventions.
* **Never `instructions.md`.** The change is kept as what it did, not as the
  words it was typed in.

Preview by default; `--confirm` writes, the project's convention. A change
that was undone is refused (it is not on the desk, so there is nothing to
keep), and so is one that aborted partway. **A change already kept** is
recognised by comparing: when the sheets and plan.json already say all of
it, there is nothing to write (`in_plan`, which also tells a full apply's
warning that a change is no longer one it would take off the desk).

## The judgement calls, announced

`input.csv` needs a category and a type for each new row, and a change's
channel does not carry a category. Both are inferred and said at INFO
(an inferred value that announces itself is not a defect):

* **category** -- that of an input already on the list that shares the new
  channel's first DCA (the horns join the category the other Horns-DCA
  channels have); else a category on the list spelled like that DCA; else
  `other`.
* **type** -- the channel's `source.type`, else `Mic`.
* **a stereo channel is two rows**, its input and its pair input (else
  "Name L" and "Name R"), because every WING input socket is mono.
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from atoo import bundle
from atoo import input_list
from atoo import journal_stack
from atoo import made_from
from atoo import save as save_module
from atoo import sheet_csv

DEFAULT_CATEGORY = "other"
DEFAULT_TYPE = "Mic"

#: The journal block a written patch carries beside `desk_plan`: the plan the
#: change was made from, so keeping it later knows exactly what it changed.
BASE_PLAN_BLOCK = "base_plan"


class PromoteError(Exception):
    """A change that cannot be promoted, phrased for a user."""


def patch_entries(bundle_dir: str | Path) -> list[journal_stack.Entry]:
    """Every change recorded on this bundle's stack, oldest first."""
    return [e for e in journal_stack.entries(bundle_dir) if e.kind == "patch" and e.change]


def _listing(bundle_dir: str | Path) -> str:
    changes = patch_entries(bundle_dir)
    if not changes:
        return "This bundle's journal records no typed changes."
    rows = []
    for entry in changes:
        undone = " (undone)" if journal_stack.reversed_by(bundle_dir, entry) else ""
        rows.append(f"  {journal_stack.change_label(entry.change)}{undone}  [{entry.id}]")
    return "The changes this bundle's journal records:\n" + "\n".join(rows)


def find_change(bundle_dir: str | Path, ref: str) -> journal_stack.Entry:
    """The change `ref` names: its number ("3", "change 3"), its journal
    entry's id, or its short name (exactly, else a unique part of it,
    either ignoring case)."""
    text = (ref or "").strip()
    wanted = text.casefold()
    changes = patch_entries(bundle_dir)
    match = re.fullmatch(r"(?:change\s*)?#?(\d+)", text, re.IGNORECASE)
    if match:
        found = [e for e in changes if e.change.get("number") == int(match.group(1))]
    else:
        found = [e for e in changes if e.id == text or Path(text).name == e.id]
        if not found:
            found = [e for e in changes if str(e.change.get("name", "")).casefold() == wanted]
        if not found:
            found = [e for e in changes if wanted and wanted in str(
                e.change.get("name", "")).casefold()]
    if not found:
        amends = [e for e in journal_stack.entries(bundle_dir)
                  if e.kind == "amend" and (e.id == text or Path(text).name == e.id)]
        if amends:
            raise PromoteError(
                f"{text} is an amend from a rebuilt plan, not a typed change: the plan it came "
                "from was already a build, so what it added is in that build's input list")
        gone = [r for r in journal_stack.pruned_rows(bundle_dir)
                if isinstance(r.get("change"), dict) and (
                    (match and r["change"].get("number") == int(match.group(1)))
                    or r.get("id") == text
                    or (wanted and wanted in str(r["change"].get("name", "")).casefold()))]
        if gone:
            raise PromoteError(
                f"{journal_stack.change_label(gone[-1]['change'])} is still on the desk, but its "
                f"journal was pruned ({bundle.JOURNALS}/ keeps only the newest "
                f"{journal_stack.keep_limit()} entries), and keeping it needs the plans it "
                "saved. Put it into the sheets in Build's step 04 by hand -- its text was: "
                f"{gone[-1]['change'].get('text')!r}")
        raise PromoteError(f"no change {text!r} in this bundle's journal.\n{_listing(bundle_dir)}")
    if len(found) > 1:
        names = "; ".join(f"{journal_stack.change_label(e.change)} [{e.id}]" for e in found)
        raise PromoteError(f"{text!r} names more than one change: {names}. Give its number.")
    return found[0]


def _read_payload(entry: journal_stack.Entry) -> dict:
    try:
        payload = json.loads(entry.path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PromoteError(f"the journal {entry.path} could not be read: {exc}") from exc
    return payload if isinstance(payload, dict) else {}


def _added_channels(payload: dict) -> list[dict]:
    """The channels this change placed on strips, from the plan it left."""
    scope = payload.get("scope") if isinstance(payload.get("scope"), dict) else {}
    strips = [s for s in scope.get("strips") or [] if isinstance(s, str)]
    block = payload.get(journal_stack.DESK_PLAN_BLOCK)
    plan = block.get("plan") if isinstance(block, dict) else None
    channels = (plan or {}).get("channels") or []
    by_slot = {f"{c.get('bank', 'ch')}:{c.get('channel')}": c
               for c in channels if isinstance(c, dict)}
    return [by_slot[s] for s in strips if s in by_slot]


def _desk_channels(payload: dict) -> list[dict]:
    block = payload.get(journal_stack.DESK_PLAN_BLOCK)
    plan = block.get("plan") if isinstance(block, dict) else None
    return [c for c in (plan or {}).get("channels") or [] if isinstance(c, dict)]


def _norm(text) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().casefold()


def _category(channel: dict, desk: list[dict], rows: list[dict]) -> tuple[str, str]:
    """`(category, why)` for a new input-list row -- see the module
    docstring's judgement calls."""
    by_name = {_norm(r.get("name")): r.get("category") for r in rows if r.get("category")}
    for dca in channel.get("dca") or []:
        for other in desk:
            if other is channel or dca not in (other.get("dca") or []):
                continue
            source = (other.get("source") or {}).get("input") or other.get("name")
            category = by_name.get(_norm(source))
            if category:
                return category, (f"the category of {source!r}, which shares its DCA "
                                  f"{dca!r}")
        categories = {_norm(c): c for c in by_name.values()}
        for spelled in (_norm(dca), _norm(dca).rstrip("s")):
            if spelled in categories:
                return categories[spelled], f"the input-list category spelled like its DCA {dca!r}"
    return DEFAULT_CATEGORY, ("no input on the list shares its DCA, and no category is spelled "
                              f"like one, so {DEFAULT_CATEGORY!r}")


def _read_input_list(path: Path) -> tuple[list[str], list[dict], str]:
    text = path.read_text(encoding="utf-8")
    # A byte-order mark (Excel's "CSV UTF-8") is not part of the first
    # column's name; see input_list.parse_input_list.
    reader = sheet_csv.dict_reader(text)
    header = list(reader.fieldnames or [])
    return header, [dict(r) for r in reader], text




# ---------------------------------------------------------------------------
# What a change changed, object by object
# ---------------------------------------------------------------------------

#: The plan's sections of named objects (a dict keyed by name).
NAMED_SECTIONS = ("busses", "dcas", "mute_groups", "outputs")
#: Top-level parts of a plan that are not the show's objects: never carried.
_NOT_CARRIED = {"meta", "notes", "channels", *NAMED_SECTIONS}

def _slot(channel: dict) -> str:
    return f"{channel.get('bank') or 'ch'}:{channel.get('channel')}"


def _objects(plan: dict) -> dict[tuple[str, str], dict]:
    """`{(section, key): object}`: channels by strip (`ch:12`), the named
    objects by name."""
    out: dict[tuple[str, str], dict] = {}
    for channel in plan.get("channels") or []:
        if isinstance(channel, dict):
            out[("channels", _slot(channel))] = channel
    for section in NAMED_SECTIONS:
        for key, entry in (plan.get(section) or {}).items():
            if isinstance(entry, dict):
                out[(section, key)] = entry
    return out


def _object_words(section: str, key: str, entry: "dict | None") -> str:
    if section == "channels":
        name = (entry or {}).get("name")
        return f"channel {name!r} ({key})" if name else f"channel {key}"
    word = {"busses": "bus", "dcas": "DCA", "mute_groups": "mute group",
            "outputs": "output"}[section]
    return f"{word} {key!r}"


def _normal(plan: dict) -> dict:
    """The plan as `patch` merges a change onto it, with what no row states
    decided as the merge decides it (`inferred.decide_unstated`) -- so a
    width the merge settled is never taken for the change."""
    from atoo import inferred

    out = copy.deepcopy(plan)
    inferred.decide_unstated(out)
    return out


def changed_fields(before: dict, after: dict) -> list[tuple[str, str, "str | None"]]:
    """What a change changed: `(section, key, field)` for each field of an
    object that differs between the plan it was made from and the plan it
    left (`field` None for an object added or taken out whole), and
    `("plan", part, None)` for a top-level part of the plan that differs."""
    was, now = _objects(before), _objects(after)
    out: list[tuple[str, str, "str | None"]] = []
    for ident in list(was) + [i for i in now if i not in was]:
        old, new = was.get(ident), now.get(ident)
        if old is None or new is None:
            out.append((ident[0], ident[1], None))
            continue
        for name in sorted(set(old) | set(new)):
            if old.get(name) != new.get(name):
                out.append((ident[0], ident[1], name))
    for part in sorted((set(before) | set(after)) - _NOT_CARRIED):
        if before.get(part) != after.get(part):
            out.append(("plan", part, None))
    return out


def in_plan(plan: dict, before: dict, after: dict) -> bool:
    """Does `plan` already say everything the change from `before` to
    `after` changed? Each changed field reads its new value there, each
    added object is there and each one taken out is gone."""
    plan, before, after = _normal(plan), _normal(before), _normal(after)
    now, have = _objects(after), _objects(plan)
    for section, key, name in changed_fields(before, after):
        if section == "plan":
            if plan.get(key) != after.get(key):
                return False
        elif name is None:
            if ((section, key) in now) != ((section, key) in have):
                return False
        elif (section, key) not in have or \
                have[(section, key)].get(name) != now[(section, key)].get(name):
            return False
    return True


def _laid_on(base: dict, laid: dict) -> set:
    """What laying the edited sheets onto `base` changed, as `_carry` names
    it: `(section, key, field)` for a field, `(section, key, None)` for an
    object added or taken out, `("plan", part, None)` for a top-level part.
    A field the change set that the sheets also changed is held by them,
    though the shapes may differ (the overlay writes the sheet's own
    spelling); one they did not change is in plan.json only."""
    laid_on = set(changed_fields(base, laid))
    # One field in two spellings: a sheet that wrote `patches` says `patch`.
    for section, key, name in list(laid_on):
        for other in _SPELLINGS.get(name, ()):
            laid_on.add((section, key, other))
    return laid_on


#: The fields a plan states two ways (`plan_outputs`: the fan-out and the
#: one patch): either is the other.
_SPELLINGS = {"patch": ("patches",), "patches": ("patch",),
              "destination": ("destinations",), "destinations": ("destination",)}


def _carry(plan: dict, before: dict, after: dict) -> list[tuple[str, str, "str | None"]]:
    """Put into `plan` (in place) whatever of the change it does not say yet:
    each changed field's new value, each added object, each object taken out.
    Returns what it put there."""
    now = _objects(after)
    carried = []
    for section, key, name in changed_fields(before, after):
        if section == "plan":
            if plan.get(key) != after.get(key):
                if key in after:
                    plan[key] = copy.deepcopy(after[key])
                else:
                    plan.pop(key, None)
                carried.append((section, key, name))
            continue
        have = _objects(plan)
        new = now.get((section, key))
        old = have.get((section, key))
        if name is None:
            if new is not None and old is None:
                if section == "channels":
                    plan.setdefault("channels", []).append(copy.deepcopy(new))
                else:
                    plan.setdefault(section, {})[key] = copy.deepcopy(new)
                carried.append((section, key, name))
            elif new is None and old is not None:
                if section == "channels":
                    plan["channels"] = [c for c in plan.get("channels") or [] if c is not old]
                else:
                    plan[section].pop(key, None)
                carried.append((section, key, name))
            continue
        if old is None or new is None or old.get(name) == new.get(name):
            continue
        if name in new:
            old[name] = copy.deepcopy(new[name])
        else:
            old.pop(name, None)
        carried.append((section, key, name))
    return carried


# ---------------------------------------------------------------------------
# The sheets, brought to say what the change says
# ---------------------------------------------------------------------------

def _channel_cell(slot: str) -> str:
    bank, _, number = slot.partition(":")
    return number if bank == "ch" else f"Aux {number}"


def _source_name(channel: dict) -> str:
    source = channel.get("source") if isinstance(channel.get("source"), dict) else {}
    return str(source.get("input") or channel.get("name") or "").strip()


def _patch_cells(channel: dict) -> list[str]:
    """The `patch` cell of each row of a channel: its socket, or `OFF`."""
    patch = channel.get("patch") if isinstance(channel.get("patch"), dict) else None
    sockets = [n for n in (patch or {}).get("sockets") or [] if isinstance(n, int)]
    group = (patch or {}).get("group")
    if not isinstance(group, str) or group == "OFF" or not sockets:
        return ["OFF"]
    return [input_list.format_socket(group, n) for n in sockets]


def _row_names(channel: dict) -> list[str]:
    source = channel.get("source") if isinstance(channel.get("source"), dict) else {}
    name = _source_name(channel)
    stereo = bool(source.get("stereo")) or len(_patch_cells(channel)) == 2
    if not stereo:
        return [name]
    pair = str(source.get("pair_input") or "").strip()
    return [name, pair] if pair else [f"{name} L", f"{name} R"]


@dataclass
class _SheetEdit:
    """One sheet's edit: its text before and after, what it says changed,
    and what the overlay needs to lay it on."""

    before: str
    after: str
    said: list[str] = field(default_factory=list)
    lines: list = field(default_factory=list)


def _input_edit(text: str, before: dict, after: dict, label: str, infos: list[str], *,
                fill_blanks: bool = True) -> "_SheetEdit | None":
    """`input.csv` with the change's channels carried: an added channel's
    rows, a dropped one's taken out, and a running one's name, patch (`OFF`
    when the change unpatched it), strip, phantom, DCAs and mute groups as
    the change left them. With `fill_blanks` False a blank DCA or mute-group
    cell stays blank (Build Changes): the value is the plan's,
    and a later rebuild decides it again."""
    from atoo import source_edit

    header, records, _end = source_edit.read_records(text)
    try:
        rows = input_list.parse_input_list(text, include_skipped=True)
    except input_list.InputListError as exc:
        raise PromoteError(f"{bundle.INPUT_LIST} does not load as it stands ({exc}), so the "
                           "change cannot be kept in it; fix the file first") from exc
    if len(rows) != len(records):
        raise PromoteError(f"{bundle.INPUT_LIST} could not be read row by row (a blank or "
                           "repeated row?), so the change cannot be kept in it")
    values = [dict(r.values) for r in records]
    keep = [True] * len(records)
    included = [r for r in rows if not r.skipped]
    said: list[str] = []
    was = {_slot(c): c for c in before.get("channels") or [] if isinstance(c, dict)}
    now = {_slot(c): c for c in after.get("channels") or [] if isinstance(c, dict)}

    def indices(channel: dict) -> list[int]:
        fed = input_list.rows_feeding(channel, included)
        return [next(i for i, r in enumerate(rows) if r is f) for f in fed]

    # Which channel the change left is which one it started with: the same
    # input wherever it now is (moved, or renumbered by an insert), then,
    # for what is left, the same strip (renamed in place).
    pairs: dict[str, str] = {}
    named: dict[str, list[str]] = {}
    for slot, channel in now.items():
        named.setdefault(_norm(_source_name(channel)), []).append(slot)
    for slot, channel in was.items():
        match = named.get(_norm(_source_name(channel))) or []
        if len(match) == 1 and match[0] not in pairs.values():
            pairs[slot] = match[0]
    for slot in was:
        if slot not in pairs and slot in now and slot not in pairs.values():
            pairs[slot] = slot
    new = [s for s in now if s not in pairs.values()]

    def set_cell(i: int, column: str, value: str, what: str) -> None:
        if (values[i].get(column) or "") != value:
            values[i][column] = value
            said.append(what)

    for slot, old in was.items():
        target = pairs.get(slot)
        channel = now.get(target) if target else None
        found = indices(old) or (indices(channel) if channel else [])
        if channel is None:
            for i in found:
                keep[i] = False
                said.append(f"row {values[i].get('name')!r} taken out "
                            f"({_object_words('channels', slot, old)} dropped)")
            continue
        if not found:
            if old != channel:
                infos.append(f"{_object_words('channels', target, channel)} has no row on "
                             f"{bundle.INPUT_LIST}, so what the change did to it is kept in "
                             f"{bundle.PLAN} only")
            continue
        names, patches = _row_names(channel), _patch_cells(channel)
        old_names, old_patches = _row_names(old), _patch_cells(old)
        source = channel.get("source") if isinstance(channel.get("source"), dict) else {}
        old_source = old.get("source") if isinstance(old.get("source"), dict) else {}
        for position, i in enumerate(found):
            row = values[i].get("name")
            if position < len(names) and position < len(old_names) \
                    and names[position] != old_names[position]:
                set_cell(i, "name", names[position], f"{row!r} renamed {names[position]!r}")
            cell = patches[position] if position < len(patches) else patches[-1]
            old_cell = old_patches[position] if position < len(old_patches) else old_patches[-1]
            if cell != old_cell:
                set_cell(i, input_list.PATCH_COLUMN, cell, f"{row!r} patch {cell}")
            if target != slot:
                set_cell(i, input_list.CHANNEL_COLUMN, _channel_cell(target),
                         f"{row!r} on channel {_channel_cell(target)}")
            if bool(source.get("phantom")) != bool(old_source.get("phantom")):
                set_cell(i, "phantom", "TRUE" if source.get("phantom") else "FALSE",
                         f"{row!r} phantom {'on' if source.get('phantom') else 'off'}")
            for column in (input_list.DCA_COLUMN, input_list.MUTE_GROUP_COLUMN):
                if not fill_blanks and not (values[i].get(column) or "").strip():
                    continue
                if list(channel.get(column) or []) != list(old.get(column) or []):
                    cells = input_list.LIST_SEPARATOR.join(channel.get(column) or [])
                    set_cell(i, column, cells, f"{row!r} {column} {cells or 'none'}")

    known = {_norm(v.get("name")) for v in values}
    skipped = {_norm(r.name) for r in rows if r.skipped}
    added_rows: list[dict] = []
    desk = [c for c in after.get("channels") or [] if isinstance(c, dict)]
    by_name = [{"name": v.get("name"), "category": v.get("category")} for v in values]
    for slot in new:
        channel = now[slot]
        name = _source_name(channel)
        if not name:
            continue
        names, patches = _row_names(channel), _patch_cells(channel)
        source = channel.get("source") if isinstance(channel.get("source"), dict) else {}
        on_list = [i for i, v in enumerate(values)
                   if keep[i] and _norm(v.get("name")) in {_norm(n) for n in [name, *names]}]
        if on_list:
            if any(_norm(values[i].get("name")) in skipped for i in on_list):
                infos.append(f"{name!r} is on the input list but skipped ('-' in its order "
                             "cell): its row now says where the change put it, and the next "
                             "build leaves it out until that '-' is cleared")
            for position, i in enumerate(on_list[:len(names)]):
                set_cell(i, input_list.CHANNEL_COLUMN, _channel_cell(slot),
                         f"{values[i].get('name')!r} on channel {_channel_cell(slot)}")
                cell = patches[position] if position < len(patches) else patches[-1]
                set_cell(i, input_list.PATCH_COLUMN, cell, f"{values[i].get('name')!r} patch {cell}")
            continue
        category, why = _category(channel, desk, by_name)
        kind = source.get("type") or DEFAULT_TYPE
        infos.append(f"{name!r}: category {category!r} -- {why}"
                     + ("" if source.get("type") else f"; type {DEFAULT_TYPE!r}, since the "
                        "channel states none"))
        if len(names) == 2:
            infos.append(f"{name!r} is stereo, so it is two rows, {names[0]!r} and "
                         f"{names[1]!r} -- every WING input socket is mono")
        for position, row_name in enumerate(names):
            cell = patches[position] if position < len(patches) else patches[-1]
            added_rows.append({
                input_list.CHANNEL_COLUMN: _channel_cell(slot),
                input_list.PATCH_COLUMN: cell, "name": row_name, "category": category,
                "type": kind, "model": source.get("model") or "",
                "phantom": "TRUE" if source.get("phantom") else "FALSE",
                input_list.DCA_COLUMN: input_list.LIST_SEPARATOR.join(channel.get("dca") or []),
                input_list.MUTE_GROUP_COLUMN: input_list.LIST_SEPARATOR.join(
                    channel.get("mute_group") or []),
                "notes": f"kept from {label}"})
            said.append(f"row {row_name!r} added, on channel {_channel_cell(slot)} from {cell}")
            known.add(_norm(row_name))
    if not said:
        return None
    table = [{"line": i, "values": values[i]} for i in range(len(values)) if keep[i]]
    table += [{"line": None, "values": row} for row in added_rows]
    new_text, _summary = source_edit.splice_input_list(text, table)
    return _SheetEdit(text, new_text, said, [row["line"] for row in table])


def _bus_edit(text: "str | None", before: dict, after: dict) -> "_SheetEdit | None":
    """`busses.csv` with the change's busses, Mains and Matrices: each filled
    cell of a row the change touched says what the change left (a blank cell
    stays blank: it means "the plan's"), a row for one it added, and `OFF`
    in the name of one it took out."""
    from atoo import sheets, source_edit

    was = {r["bus"]: r for r in sheets.bus_rows_from_plan(before)}
    now = {r["bus"]: r for r in sheets.bus_rows_from_plan(after)}
    if was == now:
        return None
    text = text or ",".join(sheets.BUS_COLUMNS) + "\n"
    _header, records, _end = source_edit.read_records(text)
    said: list[str] = []
    table, labelled = [], set()
    for i, record in enumerate(records):
        values = dict(record.values)
        parsed = sheets.parse_label(values.get("bus"))
        label = sheets.label_of(*parsed) if parsed and parsed[1] is not None else None
        if label is not None and label in was:
            labelled.add(label)
            if label not in now:
                if (values.get("name") or "").strip().upper() != sheets.REMOVED:
                    values["name"] = sheets.REMOVED
                    said.append(f"{label} taken out ({sheets.REMOVED})")
            else:
                for column in sheets.BUS_COLUMNS:
                    if column in ("bus", "notes"):
                        continue
                    old, new = was[label].get(column, ""), now[label].get(column, "")
                    cell = (values.get(column) or "").strip()
                    if old != new and cell and cell != new:
                        values[column] = new
                        said.append(f"{label} {column} {new or 'none'}")
        table.append({"line": i, "values": values})
    for label, row in now.items():
        if label not in was and label not in labelled:
            table.append({"line": None, "values": {c: row.get(c, "") for c in sheets.BUS_COLUMNS}})
            said.append(f"{label} added")
    if not said:
        return None
    new_text, _summary = source_edit.splice_bus_sheet(text, table)
    return _SheetEdit(text, new_text, said)


def _user_edit(text: str, before: dict, after: dict) -> "_SheetEdit | None":
    from atoo import source_edit, user_sheet

    was = {r["slot"]: r for r in user_sheet.rows_from_plan(before)}
    now = {r["slot"]: r for r in user_sheet.rows_from_plan(after)}
    if was == now:
        return None
    table, said, seen = [], [], set()
    _header, records, _end = source_edit.read_records(text)
    for line, record in enumerate(records):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in record.values.items()}
        slot = user_sheet.parse_slot(row.get("slot"))
        words = user_sheet.slot_words(slot) if slot is not None else None
        seen.add(words)
        values = {}
        if words in was and was.get(words) != now.get(words):
            if words not in now:
                said.append(f"{words} taken out")
                continue
            values = {c: now[words].get(c, "") for c in user_sheet.COLUMNS}
            said.append(f"{words} from {now[words].get('source') or 'nothing'}")
        table.append({"line": line, "values": values})
    for words, row in now.items():
        if words not in was and words not in seen:
            table.append({"line": None, "values": dict(row)})
            said.append(f"{words} added, from {row.get('source') or 'nothing'}")
    if not said:
        return None
    # Spliced: the rows the change does not touch keep their
    # exact text, and the BOM, line ending and any column of his own stay.
    return _SheetEdit(text, source_edit.splice_sheet(text, table, user_sheet.COLUMNS,
                                                     name=bundle.USER), said)


# ---------------------------------------------------------------------------
# Keeping a change
# ---------------------------------------------------------------------------

@dataclass
class Keeping:
    """What keeping a change in the show writes -- the preview, and what
    `--confirm` (or the page's Confirm) does."""

    label: str
    entry: "journal_stack.Entry | None"
    #: plan.json as it is, and as keeping the change leaves it.
    plan: dict
    kept: dict
    #: `{sheet: _SheetEdit}` for each sheet whose text changes.
    sheets: dict = field(default_factory=dict)
    #: What the sheets' overlay changed in the plan, in its words.
    changes: list[str] = field(default_factory=list)
    #: Fields no sheet holds, kept in plan.json only.
    plan_only: list[str] = field(default_factory=list)
    infos: list[str] = field(default_factory=list)
    already: bool = False
    #: Once written: what keeping it changed in plan.json against the plan it
    #: replaced, now plan.previous.json (`plan_history`).
    plan_changes: list[str] = field(default_factory=list)

    def files(self) -> list[str]:
        return [*self.sheets, *([] if self.already else [bundle.PLAN])]

    def summary(self) -> str:
        if self.already:
            return (f"{self.label} is already in the show: {bundle.PLAN} and the sheets say "
                    "what it changed. Nothing to write.")
        lines = [f"Keep {self.label} in the show:"]
        for sheet, edit in self.sheets.items():
            lines += ["", f"  {sheet}:"] + [f"    {line}" for line in edit.said]
        lines += ["", f"  {bundle.PLAN}:"]
        lines += [f"    {line}" for line in self.changes]
        lines += [f"    {line} (in {bundle.PLAN} only)" for line in self.plan_only]
        if not self.changes and not self.plan_only:
            lines += ["    the change, as the sheets now say it"]
        lines += ["", f"  {bundle.INSTRUCTIONS} is not touched."]
        return "\n".join(lines)


def _load_plan(directory: Path) -> dict:
    path = directory / bundle.PLAN
    try:
        plan = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise PromoteError(f"the show has no {bundle.PLAN} to keep the change in -- build or "
                           "capture it first") from exc
    except ValueError as exc:
        raise PromoteError(f"{bundle.PLAN} does not load ({exc})") from exc
    if not isinstance(plan, dict):
        raise PromoteError(f"{bundle.PLAN} is not a plan")
    return plan


def _sheet_text(directory: Path, name: str) -> "str | None":
    path = directory / name
    try:
        return path.read_bytes().decode("utf-8")
    except OSError:
        return None


def keeping(bundle_dir: str | Path, before: dict, after: dict, label: str, *,
            entry: "journal_stack.Entry | None" = None, fill_blanks: bool = True) -> Keeping:
    """`_keeping`, with a sheet whose cell `csv` cannot read refused, naming
    the line: its rows cannot be spliced, and nothing is written."""
    from atoo import source_edit

    try:
        return _keeping(bundle_dir, before, after, label, entry=entry, fill_blanks=fill_blanks)
    except source_edit.EditError as exc:
        raise PromoteError(f"{label} cannot be kept as it stands: {str(exc).rstrip('.')}. "
                           "Nothing was written.") from exc


def _keeping(bundle_dir: str | Path, before: dict, after: dict, label: str, *,
             entry: "journal_stack.Entry | None" = None, fill_blanks: bool = True) -> Keeping:
    """What keeping the change from `before` (the plan it was made from) to
    `after` (the plan it leaves) writes into this show. Pure: nothing is
    written here (`write` does that).

    The sheets are brought to say what the change says, row by row, and
    laid onto plan.json by the same overlay a Save in Build's step 04 uses,
    then verified as a Save is; what the change did that no sheet holds is
    put into plan.json directly, and said."""
    from atoo import outputs_sheet, sheets, user_sheet, verify_plan

    directory = Path(bundle_dir)
    plan = _normal(_load_plan(directory))
    before, after = _normal(before), _normal(after)
    result = Keeping(label=label, entry=entry, plan=plan, kept=plan)
    console_model = verify_plan.resolve_console_model(plan)
    overlay = sheets.Result(plan=copy.deepcopy(plan))

    text = _sheet_text(directory, bundle.INPUT_LIST)
    if text is not None:
        edit = _input_edit(text, before, after, label, result.infos, fill_blanks=fill_blanks)
        if edit is not None:
            result.sheets[bundle.INPUT_LIST] = edit
            sheets.overlay_inputs(plan, edit.before, edit.after, edit.lines, result=overlay)
    text = _sheet_text(directory, bundle.BUSSES)
    if text is not None:
        edit = _bus_edit(text, before, after)
        if edit is not None:
            result.sheets[bundle.BUSSES] = edit
            from atoo import source_edit
            rows = [r.values for r in source_edit.read_records(edit.after)[1]]
            was = [r.values for r in source_edit.read_records(edit.before)[1]]
            sheets.overlay_busses(overlay.plan, rows, before=was, result=overlay,
                                  categories=sheets.categories_by_channel(
                                      overlay.plan, _sheet_text(directory, bundle.INPUT_LIST)
                                      or ""))
    text = _sheet_text(directory, bundle.OUTPUTS)
    if text is not None:
        captured = made_from.is_captured(plan)
        new_text, said = outputs_sheet.follow_plan(text, before, after, complete=captured)
        if said and new_text is not None and new_text != text:
            result.sheets[bundle.OUTPUTS] = _SheetEdit(text, new_text, said)
            laid = outputs_sheet.overlay(overlay.plan, outputs_sheet.read_rows(new_text),
                                         complete=True, console_model=console_model)
            _merge(overlay, laid)
    text = _sheet_text(directory, bundle.USER)
    if text is not None:
        edit = _user_edit(text, before, after)
        if edit is not None:
            result.sheets[bundle.USER] = edit
            laid = user_sheet.overlay(overlay.plan, user_sheet.read_rows(edit.after),
                                      complete=True, console_model=console_model)
            _merge(overlay, laid)

    # What the sheets as edited say is what laying them on changed in the
    # plan: a field the change set that no edited row wrote --
    # a strip renamed while its input keeps its name, a send taken off a bus
    # whose `sources` cell is blank -- is the plan's alone, whichever sheets
    # the show has, and is said so.
    held = _laid_on(plan, overlay.plan)
    carried = _carry(overlay.plan, before, after)
    now, was = _objects(after), _objects(before)
    for section, key, name in carried:
        if section == "channels" and (section, key) in was and (section, key) in now and \
                _norm(_source_name(was[(section, key)])) != _norm(_source_name(now[(section, key)])):
            continue            # another input on this strip now: its row's channel cell says so
        if (section, key, name) in held:
            continue            # a sheet says it, in a shape of its own
        if section == "plan":
            result.plan_only.append(key)
        elif name is not None:
            result.plan_only.append(f"{_object_words(section, key, now.get((section, key)))}: "
                                    f"{name}")
        else:
            what = "added" if (section, key) in now else "taken out"
            result.plan_only.append(f"{_object_words(section, key, now.get((section, key)))} "
                                    f"{what}")
    if not overlay.refusals:
        sheets.refuse_new_errors(plan, overlay, console_model=console_model)
    if overlay.refusals:
        raise PromoteError(
            f"{label} cannot be kept as it stands: "
            + "; ".join(r.text() for r in overlay.refusals[:6])
            + ("; ..." if len(overlay.refusals) > 6 else "")
            + ". Nothing was written.")
    result.kept = overlay.plan
    result.changes = list(dict.fromkeys(overlay.changes))
    result.infos += [n for n in overlay.notes if n not in result.infos]
    if result.plan_only:
        n = len(result.plan_only)
        result.infos.append(
            f"{n} field(s) the change set are held by no sheet, so they are kept in {bundle.PLAN} "
            f"only (marked so above): a rebuild works {'it' if n == 1 else 'them'} out again "
            "from the input list and conventions")
    if not result.sheets and _same(overlay.plan, plan):
        result.already = True
        result.infos = []
    return result


def _merge(into, laid) -> None:
    into.plan = laid.plan
    into.notes += laid.notes
    into.refusals += laid.refusals
    into.changes += laid.changes


def _same(a: dict, b: dict) -> bool:
    strip = lambda p: {k: v for k, v in p.items() if k not in ("meta", "notes")}  # noqa: E731
    return strip(a) == strip(b)


def base_of(bundle_dir: str | Path, entry: journal_stack.Entry, payload: dict) -> dict:
    """The plan a written change was made from: what its journal recorded
    (`BASE_PLAN_BLOCK`), else the plan the newest write still standing on
    the same desk before it left there, else plan.json -- where `atoo patch`
    starts from (`cli._desk_applied_plan`)."""
    block = payload.get(BASE_PLAN_BLOCK)
    if isinstance(block, dict) and isinstance(block.get("plan"), dict):
        return block["plan"]
    earlier = []
    for other in journal_stack.entries(bundle_dir):
        if other.id == entry.id:
            break
        if journal_stack.reversed_by(bundle_dir, other) or other.kind == "undo":
            continue
        if entry.desk is None or (other.desk is not None
                                  and journal_stack.same_desk(other.desk, entry.desk)):
            earlier.append(other)
    for other in reversed(earlier):
        try:
            found = json.loads(other.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        block = found.get(journal_stack.DESK_PLAN_BLOCK) if isinstance(found, dict) else None
        if isinstance(block, dict) and isinstance(block.get("plan"), dict):
            return block["plan"]
    return _load_plan(Path(bundle_dir))


def _written(bundle_dir: str | Path, entry: journal_stack.Entry
             ) -> tuple[dict, dict]:
    """`(before, after)` for a change written to a desk: the plan it was made
    from and the plan it left there."""
    payload = _read_payload(entry)
    block = payload.get(journal_stack.DESK_PLAN_BLOCK)
    after = block.get("plan") if isinstance(block, dict) else None
    if not isinstance(after, dict):
        raise PromoteError(f"{journal_stack.change_label(entry.change)}'s journal records no "
                           "plan it left on the desk, so there is nothing to compare with")
    return base_of(bundle_dir, entry, payload), after


def promotion(bundle_dir: str | Path, ref: str) -> Keeping:
    """What keeping the written change `ref` names would write."""
    directory = Path(bundle_dir)
    entry = find_change(directory, ref)
    label = journal_stack.change_label(entry.change)
    undone = journal_stack.reversed_by(directory, entry)
    if undone:
        raise PromoteError(
            f"{label} was undone ({undone}), so it is not on the desk -- there is nothing of it "
            "to keep. Patch it again first if it is wanted.")
    if entry.aborted:
        raise PromoteError(
            f"{label} aborted partway, so only part of it is on the desk. Patch it again (or "
            "undo what landed) before keeping it in the show.")
    before, after = _written(directory, entry)
    return keeping(directory, before, after, label, entry=entry)


def kept_ids(bundle_dir: str | Path) -> set[str]:
    """The journal-entry ids of every written change plan.json already says
    (`in_plan`): kept in the show, so a full apply does not take it off."""
    directory = Path(bundle_dir)
    try:
        plan = _load_plan(directory)
    except PromoteError:
        return set()
    out = set()
    for entry in patch_entries(directory):
        try:
            before, after = _written(directory, entry)
        except PromoteError:
            continue
        if in_plan(plan, before, after):
            out.add(entry.id)
    return out


def write(bundle_dir: str | Path, result: Keeping, *, refresh=()) -> list[str]:
    """Write what `result` holds: each sheet, then plan.json with the sheets'
    fingerprints moved on where the plan was current with them, and the
    keep's INFO lines among its notes. `refresh` names sheets whose record
    moves on whatever it was (Build Changes, when the rows it built were all
    that differed: the plan now says all of that sheet). Returns the files
    written."""
    from atoo import conventions_ref, plan_freshness

    if result.already:
        return []
    directory = Path(bundle_dir)
    plan = copy.deepcopy(result.kept)
    meta = plan.setdefault("meta", {})
    keys = {bundle.INPUT_LIST: "input_list", bundle.BUSSES: "bus_sheet",
            bundle.OUTPUTS: "outputs_sheet", bundle.USER: "user_sheet"}
    written = []
    for sheet, edit in result.sheets.items():
        path = directory / sheet
        old_sha = conventions_ref.file_sha256(path) if path.is_file() else None
        bundle.atomic_write(path, edit.after)
        written.append(sheet)
        recorded = meta.get(keys[sheet])
        if isinstance(recorded, dict) and recorded.get("sha256") == old_sha:
            meta[keys[sheet]] = (save_module.input_list_record(path, directory)
                                 if keys[sheet] == "input_list"
                                 else plan_freshness.input_list_record(path, directory))
    for sheet in refresh:
        path = directory / sheet
        if path.is_file():
            meta[keys[sheet]] = (save_module.input_list_record(path, directory)
                                 if keys[sheet] == "input_list"
                                 else plan_freshness.input_list_record(path, directory))
    notes = plan.setdefault("notes", [])
    texts = {n.get("text") for n in notes if isinstance(n, dict)}
    for text in [f"{result.label} kept in the show", *result.infos]:
        if text not in texts:
            notes.append({"text": text, "source": "patch"})
    # The plan it replaces is kept as plan.previous.json, and Back out puts
    # it back.
    from atoo import plan_history

    result.plan_changes = plan_history.write_plan(directory / bundle.PLAN, plan,
                                                  by=f"keeping {result.label}")
    written.append(bundle.PLAN)
    return written


__all__ = ["BASE_PLAN_BLOCK", "Keeping", "PromoteError", "base_of", "changed_fields",
           "find_change", "in_plan", "keeping", "kept_ids", "patch_entries", "promotion",
           "write"]
