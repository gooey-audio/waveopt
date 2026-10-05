#!/usr/bin/env bash
# Install the local toolchain for WaveOpt Studio:
#   - Julia 1.12.6 (required by BEAT Engine) into ~/.local/julia-1.12.6
#   - Python 3.12 venv at python/.venv (via uv) with waveopt_studio + beat-engine
#   - BEAT Engine CPU Julia environment (instantiate + doctor)
#   - wasm32 target + wasm-bindgen-cli for the browser preview
#   - web/ npm dependencies
#
# BEAT Engine is GPL-3.0 and is installed as a separate runtime dependency;
# it is not vendored into this repository.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
JULIA_VERSION="${JULIA_VERSION:-1.12.6}"
JULIA_DIR="${JULIA_DIR:-$HOME/.local/julia-$JULIA_VERSION}"
BEAT_VERSION="${BEAT_VERSION:-0.2.0}"  # keep in step with boundary-lab main (its pyproject pin)
BEAT_WHEEL="${BEAT_WHEEL:-https://github.com/JWSound/BEAT_Engine/releases/download/v$BEAT_VERSION/beat_engine-$BEAT_VERSION-py3-none-any.whl}"
WASM_BINDGEN_VERSION="${WASM_BINDGEN_VERSION:-$(grep -A1 'name = "wasm-bindgen"' "$ROOT/Cargo.lock" 2>/dev/null | sed -n 's/version = "\(.*\)"/\1/p' | head -1)}"
export JULIA_CPU_TARGET="${JULIA_CPU_TARGET:-generic}"

step() { printf '\n==> %s\n' "$*"; }

step "Julia $JULIA_VERSION"
if [ ! -x "$JULIA_DIR/bin/julia" ]; then
  minor="${JULIA_VERSION%.*}"
  tmp="$(mktemp -d)"
  curl -fsSL "https://julialang-s3.julialang.org/bin/linux/x64/$minor/julia-$JULIA_VERSION-linux-x86_64.tar.gz" -o "$tmp/julia.tgz"
  mkdir -p "$JULIA_DIR"
  tar -xzf "$tmp/julia.tgz" -C "$JULIA_DIR" --strip-components=1
  rm -rf "$tmp"
fi
mkdir -p "$HOME/.local/bin"
ln -sf "$JULIA_DIR/bin/julia" "$HOME/.local/bin/julia"
"$JULIA_DIR/bin/julia" --version

step "Python venv (uv, Python 3.12)"
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
cd "$ROOT/python"
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"
uv pip install --python .venv/bin/python "beat-engine @ $BEAT_WHEEL" || \
  uv pip install --python .venv/bin/python "beat-engine @ git+https://github.com/JWSound/BEAT_Engine@v$BEAT_VERSION"

step "BEAT Engine CPU environment"
PATH="$JULIA_DIR/bin:$PATH" .venv/bin/python -m beat_engine instantiate --backend cpu
PATH="$JULIA_DIR/bin:$PATH" .venv/bin/python -m beat_engine doctor --backend cpu --threads 2 || true

if [ "${SKIP_WEB:-0}" != "1" ]; then
  step "wasm toolchain"
  rustup target add wasm32-unknown-unknown
  if [ -n "$WASM_BINDGEN_VERSION" ]; then
    if ! wasm-bindgen --version 2>/dev/null | grep -q "$WASM_BINDGEN_VERSION"; then
      cargo install wasm-bindgen-cli --version "$WASM_BINDGEN_VERSION" --locked
    fi
  fi

  step "web dependencies"
  cd "$ROOT/web" && npm ci
fi

step "done"
echo "Start the studio with: scripts/studio.sh"
