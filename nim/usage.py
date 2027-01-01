"""Per-generation usage ledger — the billing hook (WO-21).

Every 3D generation (or an intended paid one, logged as a dry run) appends one
JSONL line to ``projects/_usage/genlog.jsonl`` with a cost estimate. Nothing is
charged here: it is just the meter.
"""
from __future__ import annotations

import json
import os
import time

# fal.ai `fal-ai/trellis-2` pricing (verified 2026-07-05, see docs/trellis.md /
# WO-21), USD per generation by resolution. NVIDIA-hosted preview + local mocks
# are free to the user.
TRELLIS2_COST_USD = {512: 0.25, 1024: 0.30, 1536: 0.35}


def estimate_cost(provider: str, resolution: int = 1024) -> float:
    """USD a single generation would cost, by provider + resolution."""
    if provider == "trellis2":
        return TRELLIS2_COST_USD.get(int(resolution), 0.30)
    return 0.0  # nvidia-text preview, mocks — free


def ledger_path(forma_root: str) -> str:
    return os.path.join(forma_root, "projects", "_usage", "genlog.jsonl")


def record_generation(forma_root: str, *, provider: str, resolution: int, project: str,
                      ok: bool, image_sha256: str | None = None,
                      cost_usd: float | None = None, dry_run: bool = False,
                      ts: int | None = None) -> dict:
    """Append one metered entry to the ledger and return it. `dry_run` marks an
    intended-but-not-executed paid generation (still costed, so a would-be spend
    is visible before it happens)."""
    entry = {
        "ts": int(ts if ts is not None else time.time()),
        "provider": provider,
        "resolution": int(resolution),
        "cost_usd": round(float(cost_usd if cost_usd is not None
                                else estimate_cost(provider, resolution)), 4),
        "project": project,
        "image_sha256": image_sha256,
        "ok": bool(ok),
        "dry_run": bool(dry_run),
    }
    path = ledger_path(forma_root)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps(entry) + "\n")
    return entry


def read_ledger(forma_root: str) -> list[dict]:
    path = ledger_path(forma_root)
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
            except Exception:  # noqa: BLE001 - a corrupt line must not break billing reads
                continue
    return out


def ledger_totals(forma_root: str) -> dict:
    """Roll-up for the metering surface: counts + total spend + per-provider."""
    rows = read_ledger(forma_root)
    by_provider: dict[str, dict] = {}
    for r in rows:
        p = r.get("provider", "?")
        agg = by_provider.setdefault(p, {"count": 0, "costUsd": 0.0})
        agg["count"] += 1
        agg["costUsd"] = round(agg["costUsd"] + float(r.get("cost_usd", 0) or 0), 4)
    paid = [r for r in rows if float(r.get("cost_usd", 0) or 0) > 0 and not r.get("dry_run")]
    return {
        "generations": len(rows),
        "paidGenerations": len(paid),
        "dryRuns": sum(1 for r in rows if r.get("dry_run")),
        "totalCostUsd": round(sum(float(r.get("cost_usd", 0) or 0) for r in rows if not r.get("dry_run")), 4),
        "estimatedIfRunUsd": round(sum(float(r.get("cost_usd", 0) or 0) for r in rows), 4),
        "byProvider": by_provider,
    }
