#!/usr/bin/env bash
# Build Waveopt's own modules. The web package manager installs the BEM module.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
cargo build --locked --release --target wasm32-unknown-unknown -p horn-wasm -p horn-fem-wasm
wasm_dir="${CARGO_TARGET_DIR:-target}/wasm32-unknown-unknown/release"
wasm-bindgen --target web --out-dir web/src/pkg "$wasm_dir/horn_wasm.wasm"
wasm-bindgen --target web --out-dir web/src/pkg-fem "$wasm_dir/horn_fem_wasm.wasm"
