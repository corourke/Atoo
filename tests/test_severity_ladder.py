"""The severity ladder has one definition, `diagnostics.SEVERITY_ORDER`. The server sends it to the page as `severities` in the startup data,
worst first, on this machine and on another; the shell hands it to the other
scripts as `window.Atoo.severities`, and no script keeps a copy of its own
(NOTE once had to be added to six).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from atoo import diagnostics
from conftest import require_fastapi_testclient  # noqa: E402

STATIC = Path(__file__).resolve().parent.parent / "atoo" / "web" / "static"
LAN = {"client": ("203.0.113.20", 5000), "headers": {"host": "203.0.113.5:8420"}}


def _shell_blob(html: str) -> dict:
    start = html.index('id="initial-shell"')
    return json.loads(html[html.index(">", start) + 1:html.index("</script>", start)])


def test_the_ladder_is_served_worst_first_here_and_to_another_machine():
    fastapi_testclient = require_fastapi_testclient()
    from atoo.webui import create_app

    want = [s.value for s, _rank in sorted(diagnostics.SEVERITY_ORDER.items(),
                                            key=lambda item: item[1])]
    assert diagnostics.severity_names() == want == ["error", "warning", "info", "note"]
    app = create_app()
    with fastapi_testclient.TestClient(app) as here:
        assert _shell_blob(here.get("/").text)["severities"] == want
    with fastapi_testclient.TestClient(app, **LAN) as phone:
        assert _shell_blob(phone.get("/").text)["severities"] == want


def test_the_shell_reads_it_and_hands_it_on():
    shell = (STATIC / "shell.js").read_text()
    assert "const SEVERITIES = Array.isArray(startup.severities) ? startup.severities : [];" in shell
    assert "severities: { names: SEVERITIES, order: SEVERITY_ORDER, label: SEVERITY_LABEL }," in shell
    assert "SP.severities" in (STATIC / "watch.js").read_text()
    assert "SP_.severities" in (STATIC / "setup.js").read_text()
    assert "SP.severities" in (STATIC / "apply.js").read_text()


def test_no_script_keeps_a_copy_of_the_ladder():
    """Not as a ranking, a list, a table of labels or a set of counters."""
    names = diagnostics.severity_names()
    copies = [
        re.compile(r"\{\s*" + r",\s*".join(fr"{n}\s*:[^,{{}}]*" for n in names)),  # { error: 0, ...
        re.compile(r"\[\s*" + r",\s*".join(fr'"{n}"' for n in names) + r"\s*\]"),  # ["error", ...]
        re.compile(r'\[\s*\["error",'),                                    # [["error", "E", ...], ...
    ]
    for path in sorted(STATIC.glob("*.js")):
        text = path.read_text()
        for copy in copies:
            assert not copy.search(text), f"{path.name} keeps a copy of the ladder: {copy.pattern}"
