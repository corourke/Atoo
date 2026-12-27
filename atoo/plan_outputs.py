"""Where an output or a bus's dedicated output is patched, and what feeds a
Matrix: the readers every module shares, so none reads those keys itself.

The vocabulary, fixed 2026-09-28: a **socket** is the physical input or
output on the desk; a **patch** is the connection between a channel or
bus and a socket. So an output's plan entry says where it is *patched*:

    "outputs": {"Matrix 1": {"patch": {"group": "LCL", "sockets": [7, 8], "stated": true},
                             "patches": [{"group": "USB", "sockets": [47]}, ...]}}

the same `{group, sockets, stated}` shape a channel's `patch` has, and a
bus's `destination` of type `dedicated_output` carries the same pair.
`patches` is the fan-out -- one entry per socket GROUP the output feeds at
once -- and is authoritative when it is not empty; `patch` is
the first, or only, one. `patch.sockets` INSIDE a patch keeps its name:
those are the physical sockets the connection lands on.

This was `plan_compat.py`, which also read plans written before that
vocabulary (`socket`/`sockets` for `patch`/`patches`). Those plans were
rewritten and the reading of them deleted (a compatibility
path is code someone has to keep forever); `tests/test_plan_outputs.py`
fails on a file that still carries the old keys.
"""

from __future__ import annotations


def output_patch(entry):
    """The one (primary) patch of an output or a dedicated-output
    destination -- `{group, sockets, stated?}` -- or None when it states
    none (a null patch is legitimate: `output.no-patch` says so, at WARNING)."""
    if not isinstance(entry, dict):
        return None
    return entry.get("patch")


def output_patches(entry) -> list:
    """Every patch of an output or a dedicated-output destination: the
    fan-out `patches` when it is not empty, else the one `patch`, else
    `[]`. Only object entries are returned: a patch written as a list or
    a string is not a patch (the schema check names it), and every caller
    reads `.get` off what comes back -- review 2026-09-28, R4, where a
    `patch` written as a list made `verify_plan` raise."""
    if not isinstance(entry, dict):
        return []
    many = entry.get("patches")
    if isinstance(many, list) and many:
        return [p for p in many if isinstance(p, dict)]
    one = entry.get("patch")
    return [one] if isinstance(one, dict) else []


def matrix_feeds(plan) -> dict:
    """Every Matrix's feeds, by its `outputs` key: `[(kind, key, mode), ...]`
    with `kind` `channel`, `bus` or `main`, `key` the source's plan key (a
    channel's `name`, a bus's or a Main's `busses`/`outputs` key), and `mode`
    the send's stated tap or None. Its `fed_by` (one Main or bus, as a build
    writes it) and every `matrix_sends` that names it,
    in plan order. A Matrix nothing feeds has an empty list; a send naming a
    Matrix the plan does not have is left out (verify reports it)."""
    outputs = plan.get("outputs") or {}
    matrices = {name for name, entry in outputs.items()
                if isinstance(entry, dict) and entry.get("kind") == "matrix"}
    mains = {entry.get("index"): name for name, entry in outputs.items()
             if isinstance(entry, dict) and entry.get("kind") == "main"}
    feeds: dict = {name: [] for name in matrices}
    for name in matrices:
        fed_by = outputs[name].get("fed_by")
        if isinstance(fed_by, dict):
            if fed_by.get("type") == "main":
                feeds[name].append(("main", mains.get(fed_by.get("index"), f"Main {fed_by.get('index', 1)}"), None))
            elif fed_by.get("type") == "bus" and fed_by.get("name"):
                feeds[name].append(("bus", fed_by["name"], None))

    def add(kind, key, entry):
        for send in (entry.get("matrix_sends") or []) if isinstance(entry, dict) else []:
            if isinstance(send, dict) and send.get("matrix") in feeds:
                feeds[send["matrix"]].append((kind, key, send.get("mode")))

    for channel in plan.get("channels") or []:
        if isinstance(channel, dict):
            add("channel", channel.get("name"), channel)
    for key, bus in (plan.get("busses") or {}).items():
        add("bus", key, bus)
    for key, out in outputs.items():
        if isinstance(out, dict) and out.get("kind") == "main":
            add("main", key, out)
    return feeds


#: The keys plans used before 2026-09-28 (commit a0a7b3f6), and
#: what each is called now. Only for `old_keys` to name them: nothing reads
#: what they hold.
OLD_KEYS = {"socket": "patch", "sockets": "patches"}


def old_keys(plan) -> list[tuple[str, str, str]]:
    """`(where, old, new)` for each output or bus destination in `plan` that
    still says `socket`/`sockets`: verify's `plan.old-patch-key`, so a plan
    from before the rename is told plainly that its outputs cannot be read,
    rather than losing them quietly."""
    if not isinstance(plan, dict):
        return []
    found = []
    for name, entry in (plan.get("outputs") or {}).items() \
            if isinstance(plan.get("outputs"), dict) else []:
        if isinstance(entry, dict):
            found += [(f"outputs[{name}]", old, new) for old, new in OLD_KEYS.items()
                      if old in entry]
    for name, bus in (plan.get("busses") or {}).items() \
            if isinstance(plan.get("busses"), dict) else []:
        if not isinstance(bus, dict):
            continue
        dests = [("destination", bus.get("destination"))] + [
            (f"destinations[{i}]", d) for i, d in enumerate(bus.get("destinations") or [])]
        for label, dest in dests:
            if isinstance(dest, dict):
                found += [(f"busses[{name}].{label}", old, new)
                          for old, new in OLD_KEYS.items() if old in dest]
    return found
