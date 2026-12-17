#!/usr/bin/env bash
# Build the geometry, FEM and upstream BEM modules from one Cargo resolution.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
scripts/update-bem.sh
# Cargo resolves a dependency target separately from selected workspace members.
cargo build --locked --release --target wasm32-unknown-unknown -p boundary-element-solver-wasm
cargo build --locked --release --target wasm32-unknown-unknown -p horn-wasm -p horn-fem-wasm
wasm_dir="${CARGO_TARGET_DIR:-target}/wasm32-unknown-unknown/release"
wasm-bindgen --target web --out-dir web/src/pkg "$wasm_dir/horn_wasm.wasm"
wasm-bindgen --target web --out-dir web/src/pkg-fem "$wasm_dir/horn_fem_wasm.wasm"
wasm-bindgen --target web --out-dir web/src/pkg-bem --out-name boundary_element_solver \
  "$wasm_dir/boundary_element_solver_wasm.wasm"

# Keep a build stamp so parity tests also catch stale generated bindings.
revision=$(awk -F '[#"]' '/^name = "boundary-element-solver-wasm"$/ { found=1 }
  found && /^source = / { print $3; exit }' Cargo.lock)
[[ "$revision" =~ ^[0-9a-f]{40}$ ]] || { echo "Missing BEM Git revision" >&2; exit 1; }
printf '%s\n' "$revision" > web/src/pkg-bem/revision.txt
