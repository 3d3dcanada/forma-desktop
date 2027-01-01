#!/usr/bin/env python3
"""The parts, tables, threads and gears that go out with GaryCAD, copied from `domains/` by an allow list.

    python packaging/public_domains.py                      # makes packaging/public-domains/
    python packaging/public_domains.py --check <what>...    # a folder, a .deb or a .whl: fails when something of ours is in it

An allow list, so that a new private file stays home by itself. The app, the online image and the wheels all take it from here.
"""
from __future__ import annotations

from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE, PUBLIC = ROOT / "domains", ROOT / "packaging" / "public-domains"

DATA = ("cable-glands", "gasket-specs", "heat-set-inserts", "marine-electrical", "marine-plumbing", "materials", "metric-fasteners",
        "o-rings-gaskets", "print-guidelines", "sailboat-rigging")
MECHANISMS = ("__init__", "fittings", "gears", "involute", "outline", "patterns", "printability", "threads")
CATEGORIES = ("actuator", "bearing", "cad-helper", "electronics", "enclosure", "fastener", "mechanical-hardware", "motion",
              "power-transmission", "spacer", "stock", "thermal")
ALLOWED = [
    "marine/parts/manifest.json", "marine/parts/LICENSE-step.parts.txt", "marine/scripts/lookup.py", "marine/references/**/*.md",
    *(f"marine/parts/{name}/*.st[el]*" for name in CATEGORIES),
    *(f"marine/data/{name}.json" for name in DATA),
    *(f"mechanisms/{name}.py" for name in MECHANISMS),
]

# What must never go out, looked for on the finished thing. Paths are inside the shipped `domains` folder.
OURS = re.compile(r"(^|/)(marine/parts/3d3d(/|$)|marine/data/(cad-sources|print-profiles)\.json|(marine/)?templates(/|$)"
                  r"|mechanisms/(clutch|thrust|inertia|acoustics|struts|assembly_sheet)\.py|mechanisms/(references|scripts)(/|$))")
NAMES = re.compile(rb"\b(GYRONULL|SIREN|PDX-1|TALLY|RISE|CHARGE|HEWS)\b|(import|mechanisms\.)\s*(struts|clutch|thrust|inertia|acoustics|assembly_sheet)\b"
                   rb"|\"category\":\s*\"3d3d\"|\b[Tt]he owner\b")
TEXT = (".py", ".json", ".md", ".txt")


def build(out: Path = PUBLIC) -> Path:
    shutil.rmtree(out, ignore_errors=True)
    for pattern in ALLOWED:
        found = [path for path in sorted(SOURCE.glob(pattern)) if path.is_file()]
        if not found:
            raise SystemExit(f"nothing in domains/ is called {pattern}")
        for path in found:
            with open(path, "rb") as stream:
                if stream.read(20).startswith(b"version https://git"):
                    raise SystemExit(f"{path} is not here yet: git lfs pull")
            to = out / path.relative_to(SOURCE)
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, to)
    return out


def ours(files) -> list[str]:
    """What must not go out among (path, bytes). Only what lies in a `domains` folder with our parts or mechanisms counts."""
    found = []
    for path, read in files:
        inside = re.search(r"(?:^|/)(?:public-)?domains/((?:marine|mechanisms)(?:/.*)?)$", path.replace("\\", "/"))
        if not inside:
            continue
        if OURS.search(inside[1]):
            found.append(path)
        elif path.endswith(TEXT) and (name := NAMES.search(read())):
            found.append(f"{path}: {name[0].decode()}")
    return found


def check(what: Path) -> list[str]:
    if what.suffix == ".whl":
        with zipfile.ZipFile(what) as archive:
            return ours([(name, lambda name=name: archive.read(name)) for name in archive.namelist()])
    if what.suffix == ".deb":
        with tempfile.TemporaryDirectory() as folder:
            subprocess.run(["dpkg-deb", "-x", str(what), folder], check=True)
            return check(Path(folder))
    if not what.is_dir():
        raise SystemExit(f"there is no {what}")
    return ours([(path.as_posix(), path.read_bytes) for path in what.resolve().rglob("*") if path.is_file()])


def main(words: list[str]) -> int:
    if words[:1] != ["--check"]:
        out = build()
        found = check(out)
    else:
        found = [line for what in words[1:] for line in check(Path(what))]
    for line in found:
        print(f"NOT FOR OUTSIDE: {line}", file=sys.stderr)
    print("something of ours is in it" if found else "nothing of ours is in it")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
