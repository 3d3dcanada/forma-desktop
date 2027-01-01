"""Ready-made makers: one form with one set of sizes for every body of a thing, as `/forma/makers` lists them.

makers.json has the form of each one: `starts` are designs to begin with, `group` is the step a size is on, `pictures` shows
the choices as pictures, `with` sets other sizes along with a choice, `only` says when a size or a body is there, and `before`
is what a part from before a size was here gets for it. The script beside it, <id>.py, makes all its bodies, with the sizes as numbers at its
top and `piece` for which body it is. Every body carries the whole script, so it can be changed again, also in another
project. Its first line, `# GaryCAD maker: box`, says which maker it is from."""
from __future__ import annotations

import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent


def listed() -> list[dict]:
    return [{**one, "code": (HERE / f"{one['id']}.py").read_text("utf-8")} for one in json.loads((HERE / "makers.json").read_text("utf-8"))]


def usual(maker: dict) -> dict:
    return {size["key"]: size["value"] for size in maker["sizes"]}


def shows(what: dict, sizes: dict) -> bool:
    """Whether a row or a body is there with these sizes. The studio does the same in doc/makers.ts."""
    return all(sizes.get(key) in (value if isinstance(value, list) else [value]) for key, value in what.get("only", {}).items())


def script(code: str, piece: str, sizes: dict) -> str:
    """The code with these sizes at its top. The studio does the same in doc/makers.ts."""
    for name, value in {**sizes, "piece": piece}.items():
        written = json.dumps(value) if isinstance(value, str) else repr(value)
        code, found = re.subn(rf'^({name} = )(?:"(?:[^"\\\n]|\\.)*"|[^\s#]+)', lambda line: line[1] + written, code, count=1, flags=re.M)
        if not found:
            raise ValueError(f"the script has no {name}")
    return code
