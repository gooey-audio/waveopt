#!/usr/bin/env bash
# Refresh just the two crates from the solver's main branch. CI and offline
# builds can opt into the exact revision already recorded in Cargo.lock.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
if [[ "${WAVEOPT_BEM_LOCKED:-0}" != 1 && "${CARGO_NET_OFFLINE:-false}" != true ]]; then
  cargo update -p boundary-element-solver -p boundary-element-solver-wasm
fi
