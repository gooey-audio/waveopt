# WaveOpt BEM integration

[Boundary Element Solver](https://github.com/gooey-audio/boundary-element-solver)
owns the numerical solver, WebAssembly bindings, reference fixtures and
[analytical tests](https://github.com/gooey-audio/boundary-element-solver/blob/main/FORMULATION.md).
WaveOpt keeps the `horn_bem` Rust imports and the `horn-bem` streaming JSON
command used by the Python studio. The [stereo study](../../docs/stereo.md)
uses the same library for independent drives and mirrored systems.

## Following upstream

Both Cargo dependencies track the solver's `main` branch over HTTPS. Cargo
records their exact commit in the workspace `Cargo.lock`. No release, tag,
browser tarball or adjacent checkout is needed.

- `scripts/studio.sh` refreshes just the solver packages before compiling the
  native CLI and browser modules. Both builds then use the locked revision.
- `scripts/headless.sh`, standalone `npm run wasm` in `web/` and Vercel builds
  also refresh the solver before compiling. A new upstream commit takes
  effect on the next build.
- For direct Cargo commands, run `scripts/update-bem.sh` to advance the lockfile.
  Plain Cargo builds, tests and Docker builds reuse the existing lock. Commit the updated
  `Cargo.lock` to make that revision the baseline for other checkouts.
- Set `WAVEOPT_BEM_LOCKED=1` to reproduce the lockfile without refreshing.
  For an offline build with cached dependencies, set `CARGO_NET_OFFLINE=true`.

The web build compiles `boundary-element-solver-wasm` from the same Git
source as `boundary-element-solver`. It generates the bindings in
`web/src/pkg-bem` alongside WaveOpt's geometry and FEM modules. Vite bundles
the Wasm file as a local asset. The browser makes no requests to GitHub.

## Verify

With the wasm32 target and the wasm-bindgen CLI matching Cargo.lock installed,
run the following from the WaveOpt root.

```sh
scripts/update-bem.sh
cargo test --locked --release -p horn-bem -p horn-cli
cargo test --locked --release -p horn-mesh cabinet_bem
cd web
npm ci
WAVEOPT_BEM_LOCKED=1 npm run wasm
npm test -- tests/parity.test.ts tests/bem_setup.test.ts tests/acoustic_wasm.test.ts
npm run build
```

The parity suite checks the generated module's revision against both Cargo
entries, then compares pressure levels and complex impedance with the native
reference sweep. Run the numerical solver's own tests in its repository.
