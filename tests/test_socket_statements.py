"""The socket statements a sentence makes, read the way engineers and riders write them.

An offline battery: no model, no show. Every phrasing below is made up in the forms a conventions
file, an instruction or a band's rider uses, and each is read by the reader that meets it in a
build: `intent_build.stated_sockets` (where a bus or output goes out), `instructed_channels.
stated_sockets` (where a strip the conventions ask for is plugged in) and `intent_compile.
input_boxes` (which stage box inputs may overflow to). The group words are one vocabulary,
`input_list.TEXT_BOX` and `TEXT_GROUP`; the input list's patch column keeps its own strict grammar
(`input_list.parse_socket_spec`), which this does not touch.

A phrasing that names two pieces of hardware ("Dante": the W-DANTE card or the Dante module) or
is the AES / AES50 confusion ("AES 1") is not read: nothing, rather than a guess.
"""

from __future__ import annotations

import pytest

from atoo import instructed_channels, intent_build, intent_compile


OUTPUTS = [
    # Local
    ("routed to Local outputs 1-2", ("LCL", 1, 2)),
    ("Local out 3", ("LCL", 3, None)),
    ("on LCL 5", ("LCL", 5, None)),
    ("LCL5", ("LCL", 5, None)),
    ("LCL 7+8", ("LCL", 7, 2)),
    ("Lcl Out 7-8", ("LCL", 7, 2)),
    ("local XLR 6", ("LCL", 6, None)),
    ("local outputs 5 and 6", ("LCL", 5, 2)),
    ("Local 1/2", ("LCL", 1, 2)),
    ("Local outs 1 thru 4", ("LCL", 1, None)),
    ("Local output #3", ("LCL", 3, None)),
    # the stage boxes on AES50
    ("AES50-A outputs 1-2", ("A", 1, 2)),
    ("AES50 B out 9", ("B", 9, None)),
    ("AES50-A 3/4", ("A", 3, 2)),
    ("AES 50 A outs 1-2", ("A", 1, 2)),
    ("AES50-A outs 1-2 (L/R)", ("A", 1, 2)),
    ("stage box A outputs 5-6", ("A", 5, 2)),
    ("stagebox B out 1", ("B", 1, None)),
    ("Stage box C outputs 11 & 12", ("C", 11, 2)),
    ("SB A outs 7 & 8", ("A", 7, 2)),
    ("SB-B out 4", ("B", 4, None)),
    # the other groups
    ("USB 1+2", ("USB", 1, 2)),
    ("Aux out 1", ("AUX", 1, None)),
    ("card outputs 1-2", ("CRD", 1, 2)),
    ("expansion card out 5", ("CRD", 5, None)),
    ("CRD 3", ("CRD", 3, None)),
    ("module out 3", ("MOD", 3, None)),
    ("StageConnect out 4", ("SC", 4, None)),
    ("SC 4", ("SC", 4, None)),
    ("AES/EBU out 1-2", ("AES", 1, 2)),
    # nothing a reader should take for a socket
    ("Dante 1-2", None),                     # the W-DANTE card or the Dante module: not guessed
    ("AES 1-2", None),                       # AES/EBU or AES50: not guessed
    ("XLR out 5", None),                     # which box's XLR?
    ("out 3", None),
    ("a mono wedge, 2 of them", None),
    ("pre-fader at -6 dB, bus routes to main", None),
    ("the matrix 2 feeds the delays", None),
]


@pytest.mark.parametrize("text, want", OUTPUTS, ids=[t for t, _ in OUTPUTS])
def test_an_output_socket_in_words(text, want):
    got = intent_build.stated_sockets(intent_build.AskedFor("bus", "Wedge", (), text))
    assert (None if got is None else (got["group"], got["first"], got["count"])) == want


INPUTS = [
    ("source LCL 22", [("LCL", 22)]),
    ("source A 40", [("A", 40)]),
    ("source AES50-A 40", [("A", 40)]),
    ("from local 3", [("LCL", 3)]),
    ("local input 5", [("LCL", 5)]),
    ("Local XLR in 7", [("LCL", 7)]),
    ("on stage box A input 12", [("A", 12)]),
    ("SB B 3", [("B", 3)]),
    ("stagebox A 5", [("A", 5)]),
    ("AES50 A 7", [("A", 7)]),
    ("Aux in 3", [("AUX", 3)]),
    ("USB 3", [("USB", 3)]),
    ("card 9", [("CRD", 9)]),
    ("StageConnect 2", [("SC", 2)]),
    ("Dante 5", []),                         # not guessed, as above
    ("on channel 40", []),
    ("at 100 Hz", []),
    ("ULXD 4", []),
    ("SM58 2", []),
]


@pytest.mark.parametrize("text, want", INPUTS, ids=[t for t, _ in INPUTS])
def test_an_input_socket_in_words(text, want):
    assert instructed_channels.stated_sockets(text) == want


BOXES = [
    ("Patch to local inputs 1-24, then overflow to AES50-A from 1.", ("A",)),
    ("Drums are on stage box B inputs.", ("B",)),
    ("SB A takes the band's inputs.", ("A",)),
    ("The stagebox A inputs follow the list.", ("A",)),
    ("Monitors go out on AES50-B outputs.", ()),          # outputs, not inputs
    ("The stage box is by the drum riser.", ()),           # no box named
]


@pytest.mark.parametrize("text, want", BOXES, ids=[t for t, _ in BOXES])
def test_the_stage_box_a_sentence_names_for_inputs(text, want):
    assert intent_compile.input_boxes(text, None) == want


def test_a_bus_line_with_its_socket_in_rider_words_is_filled_by_code():
    """End to end through the rule that uses the output reader: a bus the reply wrote with no
    socket gets the one its line states, in a spelling the reader did not know before."""
    asked = intent_build.asked_for("## Busses\n- Drum Wedge: drums channels, pre-fader, mono, out of "
                                   "stage box B outs 3\n")
    bus = {"op": "add_bus", "name": "Drum Wedge", "mode": "pre", "stereo": False,
           "members": {"categories": ["drums"]}}
    intent_, infos = intent_build.with_stated_outputs({"ops": [bus]}, asked, "wing-rack")
    assert intent_["ops"][0]["to"] == {"output": {"group": "B", "first": 3, "count": None}}
    assert infos and "filled by code" in infos[0]
