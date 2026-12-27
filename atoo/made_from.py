"""How a plan was made, and what Rebuild Plan discards.

`plan.json` says how it was made in `meta.made_from`:

* `desk` or `snap` -- `atoo capture` read it from a desk or a `.snap`. Its
  facts no sheet holds (colors, DCA and mute-group numbers, descriptions, a
  channel's inserted effects) are the desk's, and only Save, Patch and Keep
  change them. Its Apply is partial: it never resets the desk.
* `built` -- a build compiled it from the sheets and the conventions. Every
  build writes it, so Rebuild Plan on a captured show flips the plan to
  `built`, and its next full Apply resets the desk.

Save and Keep lay their changes onto the plan and keep its `meta`, so a Save
on a captured plan leaves it captured. A plan with no `made_from` predates
the field and is read as built, which is what it was.

The product goes by the field (`is_captured`), never by inference. The
inference is kept as a check (`disagreement`): a capture states no send
level, and a build states every one, so a plan whose sends say the other
thing than its field is reported, and the field still decides.

`discards` is what Rebuild Plan says before it runs on a captured plan: the
plan-only facts it will replace with what the conventions say, by strip.
"""

from __future__ import annotations

#: The values `meta.made_from` takes.
DESK, SNAP, BUILT = "desk", "snap", "built"
CAPTURED_FROM = (DESK, SNAP)


def made_from(plan: "dict | None") -> "str | None":
    """`meta.made_from`, or None for a plan that does not say."""
    meta = plan.get("meta") if isinstance(plan, dict) else None
    value = meta.get("made_from") if isinstance(meta, dict) else None
    return value if isinstance(value, str) and value else None


def is_captured(plan: "dict | None") -> bool:
    """Was this plan read from a desk (`atoo capture`) rather than built?"""
    return made_from(plan) in CAPTURED_FROM


def mark_built(plan: dict) -> dict:
    """Set `meta.made_from` to `built`, IN PLACE; returns the plan."""
    meta = plan.get("meta")
    if not isinstance(meta, dict):
        meta = plan["meta"] = {}
    meta["made_from"] = BUILT
    return plan


def _sends(plan: dict) -> list[dict]:
    return [s for ch in plan.get("channels") or [] if isinstance(ch, dict)
            for s in ch.get("bus_sends") or [] if isinstance(s, dict)]


def disagreement(plan: dict) -> "str | None":
    """Where `meta.made_from` and the plan's contents disagree, what each
    says; None where they agree or the contents cannot tell.

    The contents' word is the send levels: a capture leaves every one to the
    desk (the mix is nobody's), and a build fills every one, from the
    conventions or the fallback. A captured plan a Patch added a send to
    states that one level and still reads as captured; so the check is all
    or none, and a plan with no sends says nothing either way."""
    sends = _sends(plan)
    if not sends:
        return None
    stated = sum(1 for s in sends if s.get("level_db") is not None)
    field = made_from(plan)
    if field in CAPTURED_FROM and stated == len(sends):
        return (f"plan.json says it was captured from the {'desk' if field == DESK else 'snapshot'} "
                f"(meta.made_from {field!r}), but it states a level on every one of its "
                f"{len(sends)} send(s), as a built plan does, where a capture leaves them to the "
                f"desk. It is treated as captured, as it says: Apply leaves the mix and never "
                f"resets the desk.")
    if field == BUILT and stated == 0:
        return (f"plan.json says it was built (meta.made_from 'built'), but none of its "
                f"{len(sends)} send(s) states a level, as a capture leaves them, where a build "
                f"fills every one. It is treated as built, as it says: a full Apply resets the "
                f"desk and writes the fallback send level.")
    return None


# --- what Rebuild Plan discards ----------------------------------------------

def _strip_word(plan: dict, ch: dict) -> str:
    n = ch.get("channel")
    bank = "Aux " if ch.get("bank") == "aux" else "Ch "
    return f"{bank}{n} {ch.get('name')}" if n is not None else str(ch.get("name"))


def _has_colour(obj: dict) -> bool:
    return obj.get("col") is not None or bool(obj.get("color"))


def _insert_words(inserts: list) -> str:
    return ", ".join(f"{i.get('model')} (FX{i.get('engine')})" if i.get("engine") is not None
                     else str(i.get("model"))
                     for i in inserts if isinstance(i, dict))


def discards(plan: dict) -> list[dict]:
    """The plan-only facts Rebuild Plan replaces with the conventions' word,
    one entry per kind: `{"what": ..., "strips": [...]}`, in the order the
    dialog says them. Empty for a plan that is not captured: a built plan's
    facts come from the conventions, and a rebuild derives them again.

    Bus inserts are not here: `busses.csv`'s `fx` column holds them, so a
    rebuild reads them back. A channel's are, by strip, since no sheet holds
    them: a preset that carries them is the way to keep them."""
    if not is_captured(plan):
        return []
    channels = [c for c in plan.get("channels") or [] if isinstance(c, dict)]
    busses = {k: b for k, b in (plan.get("busses") or {}).items() if isinstance(b, dict)}
    outputs = {k: o for k, o in (plan.get("outputs") or {}).items() if isinstance(o, dict)}
    out: list[dict] = []

    inserts = [f"{_strip_word(plan, c)}: {_insert_words(c['inserts'])}"
               for c in channels if c.get("inserts")]
    if inserts:
        out.append({"what": "a channel's inserted effects", "strips": inserts})

    colours = ([_strip_word(plan, c) for c in channels if _has_colour(c)]
               + [k for k, b in busses.items() if _has_colour(b)]
               + [k for k, o in outputs.items() if _has_colour(o)])
    sockets = (plan.get("meta") or {}).get("socket_colours") or {}
    if sockets:
        colours.append(f"{len(sockets)} socket(s)")
    if colours:
        out.append({"what": "the colors the desk had", "strips": colours})

    for key, word in (("dcas", "DCA numbers"), ("mute_groups", "mute-group numbers")):
        groups = plan.get(key) or {}
        numbered = [f"{name} {g['index']}" for name, g in groups.items()
                    if isinstance(g, dict) and g.get("index") is not None]
        if numbered:
            out.append({"what": word, "strips": numbered})

    described = [k for k, o in list(busses.items()) + list(outputs.items()) if o.get("description")]
    if described:
        out.append({"what": "descriptions", "strips": described})
    return out


def discards_lines(plan: dict, limit: int = 8) -> list[str]:
    """`discards` as one line a kind, each naming its first `limit` strips."""
    lines = []
    for entry in discards(plan):
        strips = entry["strips"]
        text = "; ".join(strips[:limit])
        if len(strips) > limit:
            text += f"; and {len(strips) - limit} more"
        lines.append(f"{entry['what'][0].upper()}{entry['what'][1:]}: {text}.")
    return lines
