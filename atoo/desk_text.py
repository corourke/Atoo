"""Text as the desk holds it: plain ASCII letters.

The WING's OSC strings are ASCII, and Atoo used to send a
non-ASCII name with `?` for each character it could not encode. "Café" went
on the wire as "Caf?", read back as "Caf?", and never matched the plan's
"Café": every preview showed the name changing again, and an amend could not
tell the strip was its own.

So a name is transliterated before it leaves Atoo: accents are stripped
(Unicode NFKD, combining marks dropped), the common letters NFKD leaves
alone are spelled out (ß as ss, æ as ae, ø as o, ł as l), and curly quotes
and dashes become straight ones. Anything still not ASCII becomes `?`.
Comparisons between the plan and the desk fold both sides the same way, so
the desk's "Cafe" is the plan's "Café". The plan and the sheets keep what
the engineer typed; each run says, at NOTE, which names it spelled
differently (`spelled_note`).

Whether the WING itself stores UTF-8 is not yet checked on a desk; if it
does, this is the one place to change.
"""

from __future__ import annotations

import unicodedata

#: Letters and punctuation NFKD does not reduce to ASCII, spelled as an
#: English keyboard would type them.
_SPELLED = {
    "ß": "ss", "ẞ": "SS", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE",
    "ø": "o", "Ø": "O", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "ð": "d", "Ð": "D",
    "þ": "th", "Þ": "Th", "ı": "i",
    "‘": "'", "’": "'", "‚": "'", "‛": "'", "′": "'",
    "“": '"', "”": '"', "„": '"', "‟": '"', "″": '"', "«": '"', "»": '"',
    "‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-", "―": "-", "−": "-",
    "…": "...", " ": " ", "•": "*", "×": "x",
}

#: What stands for a character the desk cannot hold and nothing spells.
UNWRITABLE = "?"


def for_desk(text: str) -> str:
    """`text` as the desk can hold it (see the module docstring). ASCII
    text is returned unchanged."""
    if text.isascii():
        return text
    out = []
    for ch in text:
        if ch.isascii():
            out.append(ch)
        elif ch in _SPELLED:
            out.append(_SPELLED[ch])
        else:
            base = "".join(c for c in unicodedata.normalize("NFKD", ch)
                           if not unicodedata.combining(c))
            out.append(base if base and base.isascii() else UNWRITABLE)
    return "".join(out)


def fold(value: object) -> object:
    """`for_desk` for a string, anything else as it is."""
    return for_desk(value) if isinstance(value, str) else value


def same(a: object, b: object) -> bool:
    """Whether two names are one name on the desk."""
    return fold(a) == fold(b)


def spelled_note(spelled: "dict[str, str]") -> "str | None":
    """The one NOTE a run gives for the names it spelled differently
    (`{as typed: as written}`), or None when there are none."""
    if not spelled:
        return None
    pairs = sorted(spelled.items())
    shown = ", ".join(f"{typed!r} as {written!r}" for typed, written in pairs[:8])
    if len(pairs) > 8:
        shown += f", and {len(pairs) - 8} more"
    unwritable = [typed for typed, written in pairs
                  if written.count(UNWRITABLE) > typed.count(UNWRITABLE)]
    text = (f"NOTE {len(pairs)} name(s) written with plain letters for the desk, which holds "
            f"only those: {shown}. The plan and the sheets keep what was typed")
    if unwritable:
        text += (f"; {len(unwritable)} had a character with no plain spelling, written as "
                 f"{UNWRITABLE!r}")
    return text
