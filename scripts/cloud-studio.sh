#!/usr/bin/env bash
# Run WaveOpt Studio with the Rust cabinet BEM on a cloud machine (e.g. a
# Conductor cloud workspace) so a branch can be tried in the browser.
#
#   scripts/cloud-studio.sh [branch] [--port 8765] [--no-setup] [--no-preview]
#
# - Installs only what the Rust BEM studio needs (Python venv, wasm32 target,
#   wasm-bindgen-cli at the Cargo.lock version, web npm deps); no Julia/BEAT,
#   see scripts/setup-local.sh for those. --no-setup skips this step.
# - Checks out [branch] if given (the working tree must be clean), stops a
#   studio already started by this script, and starts a new one on
#   0.0.0.0:<port> in the background. Log: .context/studio.log.
# - Shares the port at the workspace preview URL when the `conductor` CLI is
#   available (--no-preview to skip).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export PATH="$HOME/.cargo/bin:$HOME/.local/bin:$PATH"

PORT=8765
BRANCH=""
SETUP=1
PREVIEW=1
while [ $# -gt 0 ]; do
  case "$1" in
    --port) PORT="$2"; shift 2 ;;
    --no-setup) SETUP=0; shift ;;
    --no-preview) PREVIEW=0; shift ;;
    -h|--help) sed -n '2,13p' "$0"; exit 0 ;;
    -*) echo "unknown option $1" >&2; exit 2 ;;
    *) BRANCH="$1"; shift ;;
  esac
done

step() { printf '==> %s\n' "$*"; }

if [ -n "$BRANCH" ]; then
  if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
    echo "working tree has changes; commit or stash them before switching to $BRANCH" >&2
    exit 1
  fi
  step "checkout $BRANCH"
  git fetch -q origin "$BRANCH" 2>/dev/null || true
  git checkout -q "$BRANCH"
  if git rev-parse -q --verify "origin/$BRANCH" >/dev/null; then
    git merge -q --ff-only "origin/$BRANCH" 2>/dev/null || echo "note: $BRANCH has diverged from origin/$BRANCH; using the local branch"
  fi
fi

if [ "$SETUP" = 1 ]; then
  step "Python venv"
  if [ ! -x python/.venv/bin/python ]; then
    command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
    (cd python && uv venv --python 3.12 .venv)
  fi
  (cd python && uv pip install -q --python .venv/bin/python -e ".[dev]")

  step "wasm toolchain"
  rustup target add wasm32-unknown-unknown >/dev/null 2>&1
  WB="$(grep -A1 'name = "wasm-bindgen"' Cargo.lock | sed -n 's/version = "\(.*\)"/\1/p' | head -1)"
  if [ -n "$WB" ] && ! wasm-bindgen --version 2>/dev/null | grep -q "$WB"; then
    cargo install wasm-bindgen-cli --version "$WB" --locked
  fi

  step "web dependencies"
  (cd web && npm ci --silent)
fi

mkdir -p .context
PIDFILE=.context/studio.pid
if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  step "stopping previous studio (pid $(cat "$PIDFILE"))"
  kill "$(cat "$PIDFILE")" || true
  sleep 1
fi

step "building and starting the studio on port $PORT ($(git rev-parse --abbrev-ref HEAD) @ $(git rev-parse --short HEAD))"
nohup scripts/studio.sh --port "$PORT" --host 0.0.0.0 >.context/studio.log 2>&1 &
echo $! >"$PIDFILE"
until grep -qE "Uvicorn running|Traceback|^error" .context/studio.log; do
  if ! kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
    tail -20 .context/studio.log >&2
    exit 1
  fi
  sleep 2
done
if ! grep -q "Uvicorn running" .context/studio.log; then
  tail -20 .context/studio.log >&2
  exit 1
fi

URL="http://127.0.0.1:$PORT/studio"
if [ "$PREVIEW" = 1 ] && command -v conductor >/dev/null; then
  conductor preview set --port "$PORT" >/dev/null 2>&1 || true
  shared="$(conductor preview get 2>/dev/null | awk '/^URL/ {print $2}')"
  [ -n "$shared" ] && URL="${shared%/}/studio"
fi
step "studio: $URL"
