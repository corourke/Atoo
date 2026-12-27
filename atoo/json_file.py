"""Reading a JSON file a person named, where every failure is a sentence.

A plan, a `.snap`, a watch-conditions file: each is read from a path someone
typed or a page sent. Four ways it can fail besides a missing file used to
escape their loaders as a traceback in the terminal or a 500 in the page:
a path holding a NUL byte (`open` raises `ValueError`), a file that is not
UTF-8 (`UnicodeDecodeError`), text that is not JSON, and JSON nested deeper
than Python's parser recurses (`RecursionError`). `read` turns each into a
`JsonFileError` whose message says which, naming the file.
"""

from __future__ import annotations

import json
from pathlib import Path


class JsonFileError(ValueError):
    """A JSON file that could not be read, with a message for a person."""


def read(path: "str | Path", what: str = "file"):
    """The parsed contents of `path`. `what` names it in a message
    ("plan file", "watch-conditions file")."""
    name = str(path)
    try:
        text = Path(path).read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise JsonFileError(f"{what} {name!r} is not UTF-8 text -- is it the file you meant?") \
            from None
    except ValueError:
        raise JsonFileError(f"the {what} path holds a character no file name can have "
                            f"(a NUL byte): {name!r}") from None
    except OSError as exc:
        raise JsonFileError(f"couldn't read {what} {name!r}: {exc.strerror or exc}") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise JsonFileError(f"{what} {name!r} is not valid JSON: {exc}") from None
    except RecursionError:
        raise JsonFileError(f"{what} {name!r} is nested too deeply to read -- no plan, "
                            "snapshot or watch-conditions file is shaped like this") from None
