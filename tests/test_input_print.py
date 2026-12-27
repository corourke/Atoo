"""Build's input list, printed: the columns in their order,
skipped rows left out, the show's name and the date at the top, black on
white with a header row that repeats on every page."""
import datetime
import re

from atoo import input_print
from atoo.input_list import parse_input_list

from conftest import require_fastapi_testclient  # noqa: E402

LIST = (
    "order,patch,name,category,type,model,phantom,notes,stagebox\n"
    "1,AES50-A 1,Kick,drums,Mic,Beta 91A,TRUE,\"gaffed to the riser; <spare> on the cart\",A 1\n"
    "-,AES50-A 2,Guest Vox,vocals,Mic,SM58,FALSE,,A 2\n"
    "3,OFF,Snare,drums,Mic,,FALSE,,Pink 12\n"
)


def _cells(page):
    rows = re.findall(r"<tr>(.*?)</tr>", page.split("<tbody>", 1)[1])
    return [re.findall(r"<td[^>]*>(.*?)</td>", row) for row in rows]


def test_the_page_prints_the_columns_in_order_and_leaves_skipped_rows_out():
    rows = parse_input_list(LIST, include_skipped=True)
    page = input_print.render(rows, "Spring Tour", today=datetime.date(2026, 11, 4))
    heads = re.findall(r"<th class=\"[^\"]*\">(.*?)</th>", page)
    assert heads == ["Input", "Name", "Stagebox", "Type", "Model", "48V", "Patch", "Notes"]
    assert _cells(page) == [
        ["1", "Kick", "A 1", "Mic", "Beta 91A", "48V", "AES50-A 1",
         "gaffed to the riser; &lt;spare&gt; on the cart"],
        ["3", "Snare", "Pink 12", "Mic", "", "", "OFF", ""],
    ]
    assert "Guest Vox" not in page and "1 skipped row" in page
    assert "<h1>Spring Tour</h1>" in page and "4 November 2026" in page


def test_the_page_is_black_on_white_and_its_header_repeats():
    page = input_print.render([], "Show", today=datetime.date(2026, 11, 4))
    assert "background: #fff; color: #000;" in page and "color-scheme: light" in page
    assert "thead { display: table-header-group; }" in page
    assert "@media print" in page and ".c-notes { width: 26%; white-space: pre-wrap; }" in page


def test_a_list_that_will_not_read_says_why():
    page = input_print.render([], "Show", error="row 2: 'name' is required and cannot be blank")
    assert "could not be read: row 2: &#x27;name&#x27; is required" in page
    assert "<table>" not in page


fastapi_testclient = require_fastapi_testclient()


def test_the_print_route_prints_the_open_bundles_list(tmp_path):
    from atoo.webui import create_app

    show = tmp_path / "Spring Tour"
    show.mkdir()
    (show / "input.csv").write_text(LIST)
    with fastapi_testclient.TestClient(create_app(initial_bundle=str(show))) as client:
        page = client.get("/build/input-list/print")
        js = client.get("/static/shell.js").text
        html = client.get("/").text
    assert page.status_code == 200 and "<h1>Spring Tour</h1>" in page.text
    assert [cells[1] for cells in _cells(page.text)] == ["Kick", "Snare"]
    # Step 02's button opens it, locked while there are unsaved changes.
    assert 'id="input-print-btn"' in html
    assert 'window.open("/build/input-list/print", "_blank", "noopener");' in js
    assert "printBtn.disabled = !inputListLoaded || !!dirty;" in js


def test_the_print_route_without_a_bundle_says_so(tmp_path, monkeypatch):
    from atoo.webui import create_app

    monkeypatch.setenv("HOME", str(tmp_path))
    with fastapi_testclient.TestClient(create_app()) as client:
        page = client.get("/build/input-list/print")
    assert page.status_code == 404 and "no show bundle is open" in page.text
