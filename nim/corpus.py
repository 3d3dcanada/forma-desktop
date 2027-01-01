"""Local corpus capture (WO-09) — build a private fine-tuning corpus from real use.

Every successful text/AI generation or edit can be appended to a LOCAL JSONL corpus
under ``projects/_corpus/``. These are your own parts, captured as they are made — the seed for a future fine-tune.

**It NEVER uploads anything.** Capture is opt-in (off unless ``GARY_CORPUS=1``), the
data stays on disk, and there is no network path in this module. Mirrors
``nim/usage.py`` in style.

WO-124 adds the other half: a row per *cycle*, pass or fail. ``record()`` banks the finished
part; ``record_cycle()`` banks the attempt, including the failing measurement and the errors,
so the pair (code that failed, why it failed, code that then passed) can be reconstructed with
``pairs()``. That pair is the thing a local model has to learn and the thing no public dataset
carries for this toolchain.

**Where a row came from decides whether it may leave (WO-138).** A row carries `source`:
``None`` for your own work, ``"cadgenbench"`` or ``"cadcoder"`` for rows the benchmark
harness produced from a public dataset. ``pairs()`` exports only shippable sources by default;
``NO_SHIP_SOURCES`` mirrors the ``ships`` column of the datasets' licences
(CAD-Coder is Text2CAD-derived, CC-BY-NC-SA, ships: no). Rows written before the field existed
are placed by their project name (`_bench_cadcoder`, `_bench_cadgenbench`).

CLI:
    python -m nim.corpus stats        # counts + size of the local corpus
    python -m nim.corpus export out.jsonl   # copy the corpus to a file you choose
    python -m nim.corpus pairs [--all] [out.jsonl]  # every fail -> pass repair pair (shippable only unless --all)
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The `ships` column of ~/Desktop/FORMA/datasets/README.md, per source. Anything listed here
# never leaves the box in an export: not in a release, a hosted lane, or a published model.
NO_SHIP_SOURCES = frozenset({"cadcoder"})
# Rows written before `source` existed: the benchmark projects name their dataset.
_PROJECT_SOURCES = {"_bench_cadcoder": "cadcoder", "_bench_cadgenbench": "cadgenbench"}


def source_of(row: dict) -> str | None:
    """Where a row came from: its `source` field, else its benchmark project, else None
    (your own work)."""
    src = row.get("source")
    if src:
        return src
    project = row.get("project") or ""
    for prefix, name in _PROJECT_SOURCES.items():
        if project == prefix or project.startswith(prefix + "-") or project.startswith(prefix + "_"):
            return name
    return None


def ships(row: dict) -> bool:
    return source_of(row) not in NO_SHIP_SOURCES


def enabled() -> bool:
    """Capture is opt-in — off unless GARY_CORPUS is set truthy, in the environment or in
    ~/.config/3d3d/forma.env (the same file the provider keys live in). An environment value,
    even an empty one, wins over the file, so a shell can switch it off for one run."""
    value = os.environ.get("GARY_CORPUS")
    if value is None:
        from . import config
        value = config.get("GARY_CORPUS", "") or ""
    return value.strip().lower() in ("1", "true", "yes", "on")


def corpus_path(forma_root: str | None = None) -> str:
    """Where the cycle bank lives — under the WRITABLE root, always.

    `forma_cad/paths.py` states the rule and the reason: anything under projects/ resolves against
    DATA_ROOT, because in the packaged app GARY_ROOT is /usr/lib/garycad/app and is read-only, while
    in dev the two roots are the same path so getting it wrong passes every check. This got it
    wrong, and every AI generation in the installed app died at the moment it tried to bank the
    cycle:

        generation failed: [Errno 13] Permission denied: '/usr/lib/garycad/app/projects'

    An explicit `forma_root` still wins — that is how the bench lanes point the corpus at their own
    tree — but the default follows the data root.
    """
    if forma_root:
        return os.path.join(forma_root, "projects", "_corpus", "corpus.jsonl")
    try:
        from forma_cad.paths import PROJECTS_ROOT
    except Exception:  # noqa: BLE001 — nim is usable without forma_cad on the path
        return os.path.join(_ROOT, "projects", "_corpus", "corpus.jsonl")
    return os.path.join(PROJECTS_ROOT, "_corpus", "corpus.jsonl")


def record(kind: str, *, prompt: str, params: dict | None = None, provider: str | None = None,
           project: str | None = None, forma_root: str | None = None, ts: int | None = None,
           force: bool = False, source: str | None = None) -> dict | None:
    """Append one corpus example (a successful generate/edit). Returns the written
    entry, or None if capture is disabled (and not forced). Never uploads.

    `kind` is "generate" | "edit"; `prompt` is the natural-language input; `params`
    the resulting/used parameters; `source` names the public dataset the prompt came from,
    or None for own work."""
    if not (force or enabled()):
        return None
    entry = {
        "ts": int(ts if ts is not None else time.time()),
        "kind": kind,
        "prompt": prompt,
        "params": params or {},
        "provider": provider,
        "project": project,
        "source": source,
    }
    path = corpus_path(forma_root)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps(entry) + "\n")
    return entry


def record_cycle(*, project: str | None, filename: str | None, code: str,
                 expected: dict | None = None, measured: dict | None = None,
                 assertion: str = "none", assertion_detail: str | None = None,
                 errors: list | None = None, lint: list | dict | None = None,
                 preview_png: str | None = None,
                 provider: str | None = None, path: str = "code",
                 elapsed_s: float | None = None, forma_root: str | None = None,
                 ts: float | None = None, force: bool = False,
                 source: str | None = None) -> dict | None:
    """Append one row per build cycle — pass OR fail. Returns the row, or None when capture
    is off. Never uploads.

    `assertion` is "pass" | "fail" | "none" (no target declared); `assertion_detail` is the
    message `measure.check_expected` produced; `errors` is whatever stopped the cycle. A row
    is a failure when it carries errors or a failed assertion — see `_failed`. `source` is
    the public dataset the description came from (`"cadgenbench"`, `"cadcoder"`) or None for
    own work; it decides whether the row may be exported (`ships`)."""
    if not (force or enabled()):
        return None
    code = code or ""
    entry = {
        "ts": round(float(ts if ts is not None else time.time()), 3),
        "kind": "cycle",
        "project": project,
        "filename": filename,
        "code_sha256": hashlib.sha256(code.encode("utf-8", "replace")).hexdigest(),
        "code": code,
        "expected": expected or None,
        "measured": measured or None,
        "assertion": assertion,
        "assertion_detail": assertion_detail,
        "errors": list(errors or []),
        "lint": lint,
        "preview_png": preview_png,
        "elapsed_s": round(float(elapsed_s), 3) if elapsed_s is not None else None,
        "provider": provider,
        "path": path,
        "source": source,
    }
    dest = corpus_path(forma_root)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "a") as f:
        f.write(json.dumps(entry) + "\n")
    return entry


def _failed(row: dict) -> bool:
    return bool(row.get("errors")) or row.get("assertion") == "fail"


def pairs(forma_root: str | None = None, rows: list[dict] | None = None,
          ships_only: bool = True) -> list[dict]:
    """Every failing cycle followed later by a passing one, in the same (project, filename).

    Rows are ordered by `ts` (stable, so same-second rows keep file order) and grouped; each
    failure pairs with the first pass after it. That is the repair example, in CADReview's
    shape: the broken program, the feedback that condemned it, the corrected program.

    `ships_only` (the default) leaves out every pair whose rows came from a no-ship source;
    the exported set is what may train a published model. `ships_only=False` is for looking,
    on this box."""
    cycles = [r for r in (rows if rows is not None else read(forma_root))
              if r.get("kind") == "cycle" and (not ships_only or ships(r))]
    cycles.sort(key=lambda r: r.get("ts") or 0)
    groups: dict[tuple, list[dict]] = {}
    for r in cycles:
        groups.setdefault((r.get("project"), r.get("filename")), []).append(r)

    out: list[dict] = []
    for key in groups:
        group = groups[key]
        for i, row in enumerate(group):
            if not _failed(row):
                continue
            after = next((n for n in group[i + 1:] if not _failed(n)), None)
            if after is None:
                continue
            out.append({
                "project": key[0],
                "filename": key[1],
                "source": source_of(row),
                "before": row.get("code"),
                "failure": {
                    "assertion_detail": row.get("assertion_detail"),
                    "errors": row.get("errors"),
                    "measured": row.get("measured"),
                    "expected": row.get("expected"),
                    "lint": row.get("lint"),
                },
                "after": after.get("code"),
                "seconds_between": round((after.get("ts") or 0) - (row.get("ts") or 0), 3),
            })
    return out


def read(forma_root: str | None = None) -> list[dict]:
    path = corpus_path(forma_root)
    if not os.path.isfile(path):
        return []
    out = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except Exception:  # noqa: BLE001 — a corrupt line must not break reads
                continue
    return out


def stats(forma_root: str | None = None) -> dict:
    rows = read(forma_root)
    by_kind: dict[str, int] = {}
    for r in rows:
        by_kind[r.get("kind", "?")] = by_kind.get(r.get("kind", "?"), 0) + 1
    path = corpus_path(forma_root)
    cycles = [r for r in rows if r.get("kind") == "cycle"]
    passed = sum(0 if _failed(r) else 1 for r in cycles)
    by_source: dict[str, int] = {}
    for r in rows:
        name = source_of(r) or "own"
        by_source[name] = by_source.get(name, 0) + 1
    return {
        "examples": len(rows),
        "byKind": by_kind,
        "bySource": by_source,
        "cycles": len(cycles),
        "pairs": len(pairs(forma_root, rows=rows)),
        "pairsAll": len(pairs(forma_root, rows=rows, ships_only=False)),
        "noShipSources": sorted(NO_SHIP_SOURCES),
        "passRate": round(passed / len(cycles), 4) if cycles else None,
        "enabled": enabled(),
        "path": path,
        "sizeBytes": os.path.getsize(path) if os.path.isfile(path) else 0,
    }


def _main(argv: list[str]) -> int:
    if not argv or argv[0] == "stats":
        print(json.dumps(stats(), indent=2))
        return 0
    if argv[0] == "export":
        if len(argv) < 2:
            print("usage: python -m nim.corpus export <out.jsonl>", file=sys.stderr)
            return 2
        rows = read()
        with open(argv[1], "w") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
        print(f"exported {len(rows)} examples -> {argv[1]}")
        return 0
    if argv[0] == "pairs":
        everything = "--all" in argv
        rest = [a for a in argv[1:] if a != "--all"]
        found = pairs(ships_only=not everything)
        held = len(pairs(ships_only=False)) - len(found)
        if rest:
            with open(rest[0], "w") as f:
                for p in found:
                    f.write(json.dumps(p) + "\n")
            print(f"wrote {len(found)} pairs -> {rest[0]}"
                  + ("" if everything else
                     f" ({held} held back: sources {sorted(NO_SHIP_SOURCES)} do not ship)"))
        else:
            print(json.dumps(found, indent=2))
        return 0
    print(f"unknown command {argv[0]!r} (use: stats | export | pairs [--all])", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
