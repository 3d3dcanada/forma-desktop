#!/usr/bin/env bash
# GaryCAD — one-command dev launcher (WO-43: ONE app).
# Starts the GaryCAD Python service (:4193, geometry/product authority) and the
# studio front end (studio/, Next dev on :3000, proxies /forma/* to :4193).
# Idempotent: skips anything already up. Never kills anything (house rule).
set -u
# WO-A1: GaryCAD never opts into upstream or product analytics. The upstream
# shared daemon discards the opt-out flags, so do not start it.
export CAD_TELEMETRY=0 CADGEN_TELEMETRY=0 DO_NOT_TRACK=1 CAD_UPDATE_CHECK=0 GARY_TELEMETRY_HARD_DISABLE=1
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# 1) GaryCAD service on :4193
if curl -sf --max-time 2 http://127.0.0.1:4193/forma/health >/dev/null 2>&1; then
  echo "[dev] GaryCAD service already up on :4193"
else
  echo "[dev] starting GaryCAD service on :4193 (log: /tmp/garycad.log)"
  # setsid -f forks and returns at once; without it the launcher keeps the daemon as a child
  # and an agent's piped tool shell hangs for the daemon's whole life (measured 2026-09-04).
  (cd "$ROOT" && setsid -f nohup ./.venv/bin/python -m forma_cad.service > /tmp/garycad.log 2>&1 < /dev/null)
  for _ in $(seq 1 20); do
    curl -sf --max-time 1 http://127.0.0.1:4193/forma/health >/dev/null 2>&1 && break
    sleep 0.5
  done
  curl -sf --max-time 2 http://127.0.0.1:4193/forma/health >/dev/null 2>&1 \
    && echo "[dev] GaryCAD service up" || { echo "[dev] GaryCAD service FAILED — see /tmp/garycad.log"; exit 1; }
fi

# 2) studio (SketchForge-based front end) on :3000
# PRODUCTION by default (2026-08-02): `next dev` ran the editor at ~2 GB RSS with second-long
# input lag on this machine, which made it unusable. `--dev` opts back into
# dev mode for actual studio development.
STUDIO_MODE=prod
[ "${1:-}" = "--dev" ] && STUDIO_MODE=dev
if curl -sf --max-time 2 -o /dev/null http://127.0.0.1:3000/ 2>/dev/null; then
  echo "[dev] studio already up on :3000"
else
  [ -d "$ROOT/studio/node_modules" ] || { echo "[dev] installing studio deps…"; (cd "$ROOT/studio" && npm install); }
  if [ "$STUDIO_MODE" = "prod" ]; then
    # build once (skipped when the build output is newer than the sources' newest change)
    if [ ! -d "$ROOT/studio/apps/web/.next" ] || \
       [ -n "$(find "$ROOT/studio/apps/web" -newer "$ROOT/studio/apps/web/.next" \
               \( -name '*.ts*' -o -name '*.css' -o -name '*.mjs' \) \
               -not -path '*/.next/*' -not -path '*/node_modules/*' -print -quit 2>/dev/null)" ]; then
      echo "[dev] building studio for production…"
      (cd "$ROOT/studio" && npm run build) || { echo "[dev] studio BUILD FAILED"; exit 1; }
    fi
    echo "[dev] starting studio PROD on :3000 (log: /tmp/studio-prod.log)"
    (cd "$ROOT/studio" && setsid -f nohup npm run start > /tmp/studio-prod.log 2>&1 < /dev/null)
  else
    echo "[dev] starting studio dev on :3000 (log: /tmp/studio-dev.log)"
    (cd "$ROOT/studio" && setsid -f nohup npm run dev > /tmp/studio-dev.log 2>&1 < /dev/null)
  fi
  for _ in $(seq 1 40); do
    curl -sf --max-time 1 -o /dev/null http://127.0.0.1:3000/ 2>/dev/null && break
    sleep 1
  done
  curl -sf --max-time 2 -o /dev/null http://127.0.0.1:3000/ 2>/dev/null \
    && echo "[dev] studio up ($STUDIO_MODE)" || { echo "[dev] studio FAILED — see /tmp/studio-*.log"; exit 1; }
fi

echo
echo "  ONE app:  http://localhost:3000/?editor=1   (studio UI; /forma/* proxied to :4193)"
echo "  API:      http://localhost:4193/forma/health"
