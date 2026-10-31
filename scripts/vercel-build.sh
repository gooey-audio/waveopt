#!/usr/bin/env bash
# Build the static WaveOpt Studio site for Vercel (or locally):
#   landing page + waveguide modeller + enclosure modeller, with horn-wasm (geometry, lumped model)
#   horn-bem-wasm (the BEM solver, run in Web Workers) and horn-fem-wasm (cabinet vibration)
#   compiled to WebAssembly.
# Vercel runs this from the repo root; the output lands in web/dist.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

export PATH="$HOME/.cargo/bin:$HOME/.local/bin:$PATH"

# ---------------------------------------------------------------- Rust toolchain
if ! command -v cargo >/dev/null 2>&1; then
  echo "vercel-build: installing Rust (minimal profile)"
  curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs |
    sh -s -- -y --profile minimal --default-toolchain stable
  # shellcheck disable=SC1091
  source "$HOME/.cargo/env"
fi
rustup target add wasm32-unknown-unknown >/dev/null 2>&1 || true

# ---------------------------------------------------------------- wasm-bindgen CLI
# The CLI must match the wasm-bindgen crate version in Cargo.lock exactly.
WB_VERSION="$(grep -m1 -A1 '^name = "wasm-bindgen"$' Cargo.lock | awk -F'"' '/^version/ { print $2; exit }')"
if [ -z "${WB_VERSION}" ]; then
  echo "vercel-build: could not read the wasm-bindgen version from Cargo.lock" >&2
  exit 1
fi

current_bindgen() {
  command -v wasm-bindgen >/dev/null 2>&1 &&
    [ "$(wasm-bindgen --version | awk '{ print $2 }')" = "$WB_VERSION" ]
}

install_bindgen() {
  local triple=""
  case "$(uname -s)-$(uname -m)" in
    Linux-x86_64 | Linux-amd64) triple=x86_64-unknown-linux-musl ;;
    Linux-aarch64 | Linux-arm64) triple=aarch64-unknown-linux-gnu ;;
    Darwin-x86_64) triple=x86_64-apple-darwin ;;
    Darwin-arm64) triple=aarch64-apple-darwin ;;
  esac
  local dir="$HOME/.local/bin"
  mkdir -p "$dir"
  if [ -n "$triple" ]; then
    local name="wasm-bindgen-${WB_VERSION}-${triple}"
    local url="https://github.com/rustwasm/wasm-bindgen/releases/download/${WB_VERSION}/${name}.tar.gz"
    echo "vercel-build: installing wasm-bindgen ${WB_VERSION} (${triple})"
    if curl --proto '=https' --tlsv1.2 -sSfL "$url" | tar -xz -C "$dir" --strip-components=1 "$name/wasm-bindgen"; then
      return 0
    fi
    echo "vercel-build: prebuilt wasm-bindgen unavailable, compiling it instead (slow)" >&2
  fi
  cargo install wasm-bindgen-cli --version "$WB_VERSION" --locked
}

if ! current_bindgen; then
  install_bindgen
fi
hash -r
wasm-bindgen --version

# ---------------------------------------------------------------- wasm + site
echo "vercel-build: building horn-wasm, horn-bem-wasm and horn-fem-wasm"
# Keep cargo's build directory outside the project tree: Vercel's builders sweep
# the whole repo into serverless functions, so a few hundred MB of target/ would
# blow the function size limit if one ever gets created.
export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-${TMPDIR:-/tmp}/waveopt-cargo-target}"
cargo build -p horn-wasm -p horn-bem-wasm -p horn-fem-wasm --release --target wasm32-unknown-unknown
wasm-bindgen --target web --out-dir web/src/pkg \
  "$CARGO_TARGET_DIR/wasm32-unknown-unknown/release/horn_wasm.wasm"
wasm-bindgen --target web --out-dir web/src/pkg-bem \
  "$CARGO_TARGET_DIR/wasm32-unknown-unknown/release/horn_bem_wasm.wasm"
wasm-bindgen --target web --out-dir web/src/pkg-fem \
  "$CARGO_TARGET_DIR/wasm32-unknown-unknown/release/horn_fem_wasm.wasm"

# The same horn-wasm build for the Node export function (api/export/stl.ts).
# wasm-bindgen emits CommonJS here; call it .cjs so the root package's
# "type": "module" does not make Node parse it as ESM.
wasm-bindgen --target nodejs --out-dir api/_lib/wasm \
  "$CARGO_TARGET_DIR/wasm32-unknown-unknown/release/horn_wasm.wasm"
mv api/_lib/wasm/horn_wasm.js api/_lib/wasm/horn_wasm.cjs

cd web
if [ ! -d node_modules ]; then
  npm ci
fi
npm run build
echo "vercel-build: site in web/dist"
