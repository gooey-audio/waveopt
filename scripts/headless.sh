#!/usr/bin/env bash
# Build the headless enclosure pipeline (horn-cli) on a fresh Linux or macOS
# box: installs rustup if cargo is missing, builds horn-cli in release mode for
# this CPU, and prints the next commands. See docs/enclosure-headless.md.
#
#   git clone https://github.com/gooey-audio/waveopt && cd waveopt && scripts/headless.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if ! command -v cargo >/dev/null 2>&1; then
  if [ -x "$HOME/.cargo/bin/cargo" ]; then
    export PATH="$HOME/.cargo/bin:$PATH"
  else
    echo "installing rustup (stable toolchain) ..."
    command -v curl >/dev/null 2>&1 || { echo "need curl (or install Rust from https://rustup.rs)"; exit 1; }
    curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal
    export PATH="$HOME/.cargo/bin:$PATH"
  fi
fi
if ! command -v cc >/dev/null 2>&1; then
  echo "need a C linker (cc): apt-get install build-essential, or xcode-select --install on macOS"
  exit 1
fi

scripts/update-bem.sh
RUSTFLAGS="${RUSTFLAGS:--C target-cpu=native}" cargo build --release --locked -p horn-cli
BIN="$ROOT/target/release/horn-cli"
THREADS="$(getconf _NPROCESSORS_ONLN 2>/dev/null || sysctl -n hw.ncpu)"
cat <<MSG

built $BIN ($THREADS threads available)

  $BIN box bem examples/enclosures/ehr-01.json --tier lf-screen       # one cabinet BEM + score
  $BIN box search specs/ehr1.toml --bench                              # timings and a search estimate
  $BIN box search specs/ehr1.toml --dry-run                            # whole search, lumped only (seconds)
  $BIN box search specs/ehr1.toml --out runs/ehr1                      # the real search (resumable)
  $BIN box search specs/ehr1.toml --out runs/ehr1 --shard 0/4          # one of 4 machines
MSG
