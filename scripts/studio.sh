#!/usr/bin/env bash
# Build the wasm + web UI (if needed) and start WaveOpt Studio.
#   scripts/studio.sh [--port 8765] [--host 127.0.0.1] [--no-solver]
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export PATH="$HOME/.cargo/bin:$HOME/.local/bin:$PATH"
# Resolve the solver once so a push during startup cannot split the builds.
scripts/update-bem.sh
cargo build --locked --release --quiet -p horn-cli -p horn-bem
if [ "${SKIP_WEB_BUILD:-0}" != "1" ]; then
  (
    cd web
    if [ ! -x node_modules/.bin/vite ]; then
      npm ci
    fi
    WAVEOPT_BEM_LOCKED=1 npm run wasm >/dev/null
    npm run build >/dev/null
  )
fi
exec python/.venv/bin/python -m waveopt_studio serve "$@"
