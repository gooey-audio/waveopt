# Waveopt BEM integration

[Boundary Element Solver](https://github.com/gooey-audio/boundary-element-solver)
owns the numerical implementation, mesh validation, benchmarks, reference fixtures
and [analytical tests](https://github.com/gooey-audio/boundary-element-solver/blob/v0.1.0/FORMULATION.md).
Waveopt keeps the `horn_bem` Rust imports and the `horn-bem` streaming JSON command
used by the Python studio. Cargo fetches the tagged Rust library over HTTPS and
compiles it for the host. No sibling checkout is required.

The browser worker imports `@gooey-audio/boundary-element-solver-web` from a
[GitHub release](https://github.com/gooey-audio/boundary-element-solver/releases).
The npm and pnpm lockfiles pin the tarball by SHA-512. Vite bundles the Wasm
file as a local asset, so solving in the browser makes no requests to GitHub.
Only geometry and FEM are compiled to Wasm in this repository.

## Verify

From the Waveopt root, run the CLI integration tests and the browser parity suite.

```sh
cargo test --locked --release -p horn-bem
cd web
npm ci
npm run wasm
npm test -- tests/parity.test.ts tests/bem_setup.test.ts tests/acoustic_wasm.test.ts
npm run build
```

## Upgrade the solver

1. Pick a release with a tested web tarball. Set the Git tag in this crate's
   `Cargo.toml` and run `cargo check -p horn-bem` to update `Cargo.lock`.
2. In `web/`, update the dependency URL in `package.json` to the same release.
   Regenerate both locks with `npm install --package-lock-only` and
   `pnpm install --lockfile-only` (pnpm 10).
3. Run the checks above. The parity suite checks the installed web package's
   version and source commit against Cargo's lockfile, then compares pressure
   levels and complex impedance with the native reference sweep.
