# horn-bem

Native Rust exterior acoustic boundary element solver for the waveguide/horn
design studio. It replaces the BEAT Engine (Julia, GPL) subprocess. Features:

- Burton–Miller formulation, so there are no fictitious interior resonances.
- Collocation at element centroids with piecewise-constant pressure on flat
  triangles.
- Analytic/polar singular integrals, adaptive near-singular quadrature and
  image-method symmetry (`Off`, `X`, `XY`).
- Dense LU via [`faer`](https://crates.io/crates/faer) in complex f64 (default)
  or f32, with rayon-parallel assembly.

```
cargo build -p horn-bem --release
cargo test  -p horn-bem --release -- --nocapture   # prints the error tables below
cargo run   -p horn-bem --release --example bench [-- f32|both]
```

## 1. Conventions

| Item | Convention |
|---|---|
| Time dependence | `exp(+iωt)` |
| Green's function | `G(x,y) = exp(-ik r) / (4π r)`, `k = ω/c`; outgoing waves `∝ e^{-ikr}/r` |
| Normals | out of the solid into the fluid (triangles CCW seen from the air) |
| Velocity | `v_n` (m/s) along that normal; per tag (`velocities`) or per triangle (`element_velocities`) |
| Neumann data | `∂p/∂n = -iωρ v_n` (Euler equation for `exp(+iωt)`) |
| Fluid | `ρ = 1.21 kg/m³`, `c = 343 m/s` by default (`SolveOptions`) |
| Impedance | `Z_tag = F_tag / v_tag`, `F_tag = ∫_tag p dS` over the full, symmetry-expanded body |
| Signs | radiation resistance `Re Z > 0`; mass loading `Im Z = +ωM > 0` |
| Power | `P = ½ Re ∫ p v̄_n dS` (full body) |

Pulsating sphere in this convention:
`p(r) = iωρ a² v e^{-ik(r-a)} / (r (1+ika))` and `Z = 4πa²ρc · ika/(1+ika)`.

**Independent radiators.** For a full mesh with separate tags, use
`prep.volume_velocity_excitation(tag, flow)` for each piston. It divides
the complex volume velocity in m³/s by the symmetry-expanded tag area.
Pass those vectors to `solve_sweep_multi` to obtain one pressure transfer
per drive, using one matrix factorisation per frequency. Dense field grids
also share observation integrals across the drives. Scale the complex
transfers by the desired frequency-dependent gains and sum before taking
magnitudes. Use `Symmetry::Off` across independently driven left/right
sources. See the [stereo study](../../docs/stereo.md) for a worked example.

**Mirrored full meshes.** The optional `prep.with_x_parity()?` checks that
triangle `i + N/2` is the reflection of triangle `i` across X = 0, with
its last two corners exchanged. The full operator has block rows
`[A B]` and `[B A]`. Assemble `A+B` and `A−B` from half the columns,
factor each once, and solve for the half-sum and half-difference of the
full right-hand sides. Reconstruct both halves before field integration
and force and power calculations. This halves dense matrix storage and
reduces the leading LU work to one quarter. It preserves odd fields,
asymmetric drive and the original surface ordering. Tags need no special
relationship. `Symmetry::X` imposes an even solution and cannot be used
in combination with this option.

**Comparing with BEAT.** BEAT writes `G = e^{ikr}/(4πr)` (an `exp(-iωt)` kernel)
and also has a phasor-convention option.

- If BEAT's output is in `exp(+iωt)` phasors, compare directly.
- If its output is in `exp(-iωt)` phasors, compare with complex conjugates:
  `p_BEAT = conj(p_horn-bem)` and `Z_BEAT = conj(Z_horn-bem)` for real
  velocity amplitudes. In general `p_BEAT(v) = conj(p(conj v))`.

Magnitudes, SPL, directivity and radiation resistance are identical in both
conventions. Phase, group delay and the sign of the reactance flip. A quick
check is the on-axis phase of a compact source. In this crate it lags by
`kr` (`∝ e^{-ikr}`), and `Im Z > 0` at low frequency.

## 2. Formulation

### Integral equations

Let `V`, `K`, `K'` and `W` be the single-layer, double-layer, adjoint
double-layer and hypersingular operators, with kernels `G`, `∂G/∂n_y`,
`∂G/∂n_x` and `∂²G/∂n_x∂n_y`. For `x` in the fluid:

```
p(x) = ∫_S [ p(y) ∂G/∂n_y − G q(y) ] dS_y ,   q = ∂p/∂n
```

At a smooth surface point this gives two equations:

- the conventional equation (CBIE): `½p − Kp = −Vq`;
- its normal derivative (HBIE): `Wp = ½q + K'q`.

Burton–Miller adds the HBIE times `α` to the CBIE. The system that is solved
is:

```
(½I − K − αW) p = −(V + α(½I + K')) q
```

Unknowns are the element pressures `p_j`. Collocation is at the centroids,
which are always smooth points of the faceted surface, so the free term is ½.

**Coupling parameter.** `α = -i s(kR) / k`. This is the complex conjugate of
the usual `i/k` for `exp(-iωt)`, so the system is the exact conjugate of the
classic one.

- `R` is the radius of a ball that contains the full body (half the bounding
  box diagonal, or `SolveOptions::reference_radius`).
- `s` is a smooth cubic step from 0 at `kR = 1` to 1 at `kR = 2.5`
  (`SolveOptions::coupling_ramp`).

Why the ramp: by domain monotonicity, the interior Dirichlet problem has no
eigenvalue below `k = π/R`, so the plain CBIE cannot fail there. With
piecewise-constant collocation, the HBIE is clearly less accurate than the
CBIE for the tiny radiation resistance at low `ka`, especially near sharp
edges. Measured on the recessed cylinder with the full `α = -i/k` at 100 Hz,
`Re Z` was 17% low. With the ramp, low frequencies get CBIE accuracy, and full
Burton–Miller is active well before the first possible fictitious frequency.
Use `coupling_ramp: [0, 0]` to get the classic `α = -i/k` at all
frequencies.

**Consistent `K'` on faceted surfaces.** Centroid collocation of `K'` on a
polyhedron has an O(h) artefact. Near facet kinks, `n_x·∇V` has edge layers,
which make `½ + Σ_j K'_ij ≈ +0.02` on a 1280-triangle sphere instead of 0.
Through `α`, that artefact becomes a surface-pressure error of about `ρc·v·0.02`,
independent of frequency. Measured effect:

- pulsating sphere at `ka = 0.1`: 17% impedance error without the fix;
- 1.1–1.7% impedance error at higher `ka` without the fix.

The element average of the artefact vanishes, since `∫_S (½ + K'[1]) dS = 0`
exactly. The solver therefore replaces the collocated static `K'` of every
near pair (`d < 4h`) by its element average over the receiving triangle.

- This is computed in transposed form, `(1/|T_i|) ∫_{e_j} Ω_{T_i}(y)/4π dS_y`.
  `Ω_{T_i}(y)` is the closed-form solid angle of triangle `T_i` seen from `y`
  (Van Oosterom–Strackee), so the integrand stays bounded.
- The correction is static (frequency independent), so it is precomputed once
  in `PreparedProblem` and adds no cost per frequency.

With the fix, the impedance error is 0.16–0.4% over the whole `ka` range
(`QuadratureOptions::kp_element_average`).

### Matrix entries

The kernels use `R = x − y` and `h = ik + 1/r`:

```
G           = e^{-ikr}/(4πr)
∂G/∂n_y     =  G h (R·n_y)/r
∂G/∂n_x     = −G h (R·n_x)/r
∂²G/∂n_x∂n_y = G [ (ik/r + 1/r²)(n_x·n_y) − (3/r² + 3ik/r − k²)(R·n_x)(R·n_y)/r² ]
```

### Singular self terms

The self element is the receiving element itself. On a flat element
`K_ee = K'_ee = 0`, because `R·n = 0`. For `V` and `W` the solver uses polar
coordinates `(ρ, φ)` around the centroid, split into three sub-triangles, one
per edge. Each edge is at perpendicular distance `d`, with `R(φ) = d / cos φ`.
The radial integrals are exact:

```
V_ee = (1/4π) ∫ (1 − e^{-ikR})/(ik) dφ
W_ee = (1/4π) ∫ f.p.∫_0^R e^{-ikρ}(ik/ρ + 1/ρ²) dρ dφ = −(1/4π) ∫ e^{-ikR}/R dφ − ik/2
```

The second line uses `d/dρ[−e^{-ikρ}/ρ] = e^{-ikρ}(ik/ρ + 1/ρ²)`. The Hadamard
finite part drops the `1/ε` term of an excluded disc. This equals the limit of
the normal derivative of the double layer at the panel. For example, for a
disc of radius `a` with `k = 0` it gives `−1/(2a)`.

- The static parts are analytic: `∫R dφ = d·asinh(s/d)` and
  `∫dφ/R = [s/√(s²+d²)]/d`, where `s` is the coordinate along the edge.
- The smooth dynamic remainders are integrated with Gauss–Legendre after the
  substitution `s = d sinh t`. That substitution keeps skinny triangles
  accurate.

The unit tests in `src/integrate.rs` verify these formulas independently on
four triangle shapes (equilateral, obtuse, right-angled, skinny) at
`k = 0.01…150` (`kh` up to 6):

| Check | Method | Max relative error |
|---|---|---|
| `V_ee` | Duffy-transformed 48×48×8 Gauss of the full kernel | 1.3e-14 |
| `W_ee` | brute force: full hypersingular kernel integrated numerically over the element minus a disc of radius `ε = 1e-4 h` (log-graded radial Gauss), plus the analytic finite part of the disc `½(−e^{-ikε}/ε − ik)` | 1.3e-10 |
| `W_ee`, `V_ee` static | equilateral closed form | 1e-10 |

### Near-singular and regular integrals

The distance ratio is `d/h`: distance from the target to the element
centroid over the element diameter.

| `d/h` | `kh ≤ 1.5` | `kh > 1.5` (element large vs. wavelength) |
|---|---|---|
| ≥ 4 | 3-point rule (`kh ≤ 0.8`), else 7-point | collapsed Gauss `n×n`, `n = ⌈2.5 + kh/2.2⌉` |
| 2 … 4 | 7-point degree-5 Radon rule | collapsed Gauss `n×n` |
| < 2 | recursive 1→4 subdivision until every leaf has `d/h_leaf ≥ 2` (max depth 8); leaves use the 7-point rule, or the collapsed rule if `k h_leaf > 1.5` | same |

The order rule for large elements is an accuracy model, measured by the test
`osc_rule_accuracy`. The worst targets are in-plane, because they see the
full phase range `kh`. For elements up to `kh = 22` (3.5 wavelengths), at
distance ratios 0.3–30 including in-plane and adjacent targets, the error
against a deep reference is at most 7.5e-6 for `V`, `K`, `K'` and `W`. That
matches the 7-point rule at `kh = 1.5`.

The large-element points are built once per frequency per element and shared
by the matrix, RHS and field evaluation. Earlier versions subdivided large
elements 1→4 until `kh_leaf ≤ 1.5`, even for distant targets. That costs
`7·4^⌈log₂(kh/1.5)⌉` points per element and target: 1792 at `kh = 22`,
against 169 now. See §4b.

This covers adjacent elements, image elements next to the symmetry planes and
field points close to the surface. Checks:

- A target 0.3h from an element agrees with a 12-level reference to better
  than 1e-5 for `V`, `K`, `K'` and `W`.
- **Exact discrete identities:** on any closed polyhedron, `Σ_j K_ij = −½` and
  `Σ_j W_ij = 0` (Laplace). These test all singular and near-singular
  quadrature at once, including images and 90° edges.
  - `|ΣK + ½| ≤ 1.4e-6`
  - `|ΣW| / |W_ii| ≤ 4e-6`
  - (test `discrete_laplace_identities`)
- Tightening every quadrature parameter (ratios 4/10, `kh` limits 0.3/0.5, 24
  angular points) changes `Z` and `p` by at most 6e-4. This is well below the
  discretisation error.

### Symmetry

Image method:

- **`X`**: the mesh holds only `x ≥ 0`, and the solution is even in `x`.
- **`XY`**: the mesh holds only `x ≥ 0, y ≥ 0`, and the solution is even in
  `x` and `y`.
- Images are handled by reflecting the collocation point and normal instead of
  the element: `G(x, Py) = G(Px, y)` and `R·Pn_y = (Px−y)·n_y`. Element data is
  therefore shared, and the winding flip of reflected triangles never needs
  explicit handling. For the averaged `K'`, the reflected receiving triangle is
  reordered to stay CCW.
- Unknowns live on the reduced mesh.
- Forces, impedance and power are multiplied by 2 or 4.
- Field points may lie anywhere.

### Linear solve and data reuse

- Assembly runs column by column (faer is column-major), in parallel with rayon.
- The RHS only loops over driven elements.
- The solve is an in-place partial-pivoting LU (`faer::linalg::lu`): no matrix
  copy, so the f64 matrix takes 16·N² bytes and f32 takes 8·N² bytes.
- With `Precision::F32`, integration still runs in f64; the matrix is stored
  and factored in f32. This differed from f64 by about 1e-7 relative in the
  test.

`PreparedProblem` holds the frequency-independent data:

- validated and snapped mesh;
- element centroids, normals, areas and diameters;
- 3- and 7-point quadrature points;
- the reflection set;
- the sparse table of static `K'` averaging corrections for near pairs.

Per frequency, the large-element quadrature points are built once (see
above). Near-field subdivision points are regenerated on the fly. Storing them
would cost O(N·neighbours·points) memory, and generating them is cheap next to
the complex exponentials.

The kernel's `e^{-ikr}` uses an inlined Cody–Waite / fdlibm `sin_cos`. Its
error is ≤ 1e-13 for `kr < 2e4` (test `fast_sin_cos_accuracy`), and it falls
back to libm beyond `1e5`.

**Concurrent frequencies.** At a few hundred to a couple of thousand unknowns,
a single frequency cannot keep all cores busy: the LU and the many small
near-field tasks scale poorly. `solve_sweep` therefore solves frequencies
concurrently when `N ≤ parallel_frequencies_max_n` (default 2500) and one
matrix per thread fits in 2 GiB.

- Each concurrent frequency runs a sequential LU inside the nested rayon
  assembly.
- Results still reach the callback, and the CLI's output stream, strictly in
  input order, each as soon as all earlier frequencies are done.
- The per-frequency `timings` are then wall-clock times under contention.

### Mesh validation (`BemError`)

Checks run on entry:

- tag count; vertex index range; finite coordinates;
- degenerate triangles (repeated index or area < 1e-14·diag²);
- triangles lying inside a symmetry plane;
- non-manifold edges;
- inconsistent orientation (a directed edge used twice);
- open edges that are not on an active symmetry plane (relax with
  `allow_open_edges`);
- vertices on the wrong side of a symmetry plane. Vertices within
  `1e-6 × bbox diagonal` of a plane are first snapped onto it.
- inverted normals, detected by the sign of `∫ x n_x dS`. This is the volume by
  the divergence theorem, and it stays valid with open cuts on `x = 0` and
  `y = 0`, because `x n_x = 0` on both.

## 3. Validation (release build, `cargo test -p horn-bem --release -- --nocapture`)

Bodies: sphere `a = 0.1 m` meshed as an icosphere with 2000 flat triangles
(about 9–13 elements per wavelength at `ka = 5`), and an octasphere with 2048
triangles whose edges lie in the symmetry planes.

**Pulsating sphere** (`v_n = 1`):

- Far field is at r = 2 m in 7 directions.
- Near field is in 3 directions at r = 0.102, 0.11 and 0.15 m (down to 2 mm
  from the surface).
- `ka = π` is the first interior Dirichlet eigenvalue.

| ka | far-field max \|ΔL\| (dB) | max phase err (°) | Z err (%) | Re Z err (%) | near-field max \|ΔL\| (dB) | CBIE-only \|ΔL\| (dB) |
|---|---|---|---|---|---|---|
| 0.1 | 0.027 | 0.001 | 0.40 | 0.61 | 0.027 | |
| 0.5 | 0.024 | 0.011 | 0.38 | 0.54 | 0.024 | |
| 1.0 | 0.019 | 0.046 | 0.30 | 0.37 | 0.019 | |
| 2.0 | 0.011 | 0.143 | 0.23 | 0.25 | 0.011 | 0.019 |
| **π** | **0.004** | 0.298 | 0.18 | 0.19 | 0.004 | **1.119** (fictitious resonance) |
| 4.0 | 0.009 | 0.430 | 0.16 | 0.16 | 0.009 | |
| 5.0 | 0.015 | 0.513 | 0.17 | 0.17 | 0.008 | |

Required tolerances were 0.3 dB, a few degrees, and 2% on Z. The phase error
grows with `ka`, as expected for piecewise-constant elements.

**Oscillating rigid sphere (dipole)** (`v_n = cos θ`, 13 angles in a tilted
meridian plane, r = 2 m):

- Directivity and magnitude are compared with the analytic
  `p = iωρUa³cosθ(1+ikr)e^{-ik(r-a)}/(r²(2+2ika−k²a²))`.
- The mechanical impedance `F_z/U = (4πa³ρ/3)·iω(1+ika)/(2+2ika−k²a²)` is
  checked too.
- `ka = 4.4934` is the first `n = 1` interior eigenvalue.

| ka | max \|ΔL\| (dB) | max phase (°) | null at 90° (dB) | F_z/U err (%) |
|---|---|---|---|---|
| 0.2 | 0.042 | 0.000 | −313 | 0.33 |
| 1.0 | 0.034 | 0.003 | −321 | 0.33 |
| 2.0 | 0.019 | 0.122 | −321 | 0.17 |
| π | 0.019 | 0.282 | −325 | 0.15 |
| 4.4934 | 0.031 | 0.434 | −312 | 0.13 |
| 5.0 | 0.030 | 0.537 | −327 | 0.12 |

**Interior monopole (Green's identity).** The Neumann data is the element
average of `∂G(x, x0)/∂n` for a monopole inside the sphere (octasphere, 2048
triangles). The solved exterior field is checked against `G` at 9 points,
including near-field points. With symmetry, the image sources are included.

| symmetry | source x0 (m) | ka = 0.3 | ka = π | ka = 4.5 |
|---|---|---|---|---|
| Off | (0.03, −0.02, 0.04) | 0.003 dB / 0.01° | 0.033 dB / 0.25° | 0.045 dB / 0.36° |
| X | (0, 0.03, −0.02) | 0.001 dB / 0.01° | 0.019 dB / 0.17° | 0.028 dB / 0.17° |
| XY | (0, 0, 0.03) | 0.004 dB / 0.01° | 0.016 dB / 0.22° | 0.020 dB / 0.26° |

**Symmetry agreement.** The same octasphere was solved Off (N = 2048), X
(1024) and XY (512).

- Maximum difference: 4e-15 dB, and Z agrees to round-off. The discretisation
  is identical, so the image method reproduces the full solve exactly.
- Off vs analytic: 0.011 dB.

**Horn-like open-cavity body.** A closed cylinder (R = 0.1 m, L = 0.2 m) with
a 0.05 m-radius disc recessed 0.03 m and driven. Solved Off (2432), X (1216)
and XY (608):

- Off/X/XY agree to 8e-7 dB (the mesh is mirror-symmetric up to trigonometric
  round-off).
- No NaNs at 5, 500, 1500 or 3000 Hz.
- `Re Z > 0` and `P > 0`.
- At 5 Hz the far field at 50 m matches a compact monopole of volume velocity
  `vπr_d²` within 0.066 dB.

**Burton–Miller on the horn-like body.** A 2.5 Hz scan from 1600 to 1700 Hz
crosses a fictitious CBIE resonance near 1650 Hz:

- the CBIE impedance jumps by 45% (max relative second difference 1.8);
- the Burton–Miller curve stays smooth (max relative second difference
  1.6e-5).

**Other checks:**

- f32 vs f64 agree to 7e-8 relative.
- Each `BemError` case is triggered by a dedicated test.
- The CLI is tested end-to-end.

## 4. Benchmarks

### 4a. Synthetic bodies, single frequency

Measured per frequency (`solve_frequency`, no concurrency), at 1000 Hz, with
100 field points. The VM has 8 vCPUs,
but the sandbox cgroup caps the process at 6 CPUs, so rayon runs 6 threads.
CPU: Xeon @ 2.9 GHz. Each cell is the best of 3 runs
(`cargo run -p horn-bem --release --example bench -- both`).

- `sphere`: every element is driven, which is the worst case for the RHS.
- `horn-like`: recessed cylinder with only the disc driven, which is typical.

Times are in seconds.

| body | N | precision | assembly | RHS | LU | solve | field | total |
|---|---|---|---|---|---|---|---|---|
| sphere | 980 | f64 | 0.051 | 0.040 | 0.038 | 0.004 | 0.003 | 0.136 |
| sphere | 2000 | f64 | 0.197 | 0.131 | 0.226 | 0.010 | 0.005 | 0.577 |
| sphere | 3920 | f64 | 0.751 | 0.460 | 1.231 | 0.027 | 0.010 | 2.517 |
| horn-like | 1904 | f64 | 0.278 | 0.022 | 0.241 | 0.011 | 0.007 | 0.567 |
| horn-like | 4000 | f64 | 0.843 | 0.074 | 1.346 | 0.034 | 0.011 | 2.407 |
| horn-like | 7616 | f64 | 2.539 | 0.203 | 7.379 | 0.083 | 0.028 | 10.32 |
| sphere | 980 | f32 | 0.046 | 0.036 | 0.030 | 0.002 | 0.002 | 0.116 |
| sphere | 2000 | f32 | 0.153 | 0.119 | 0.149 | 0.007 | 0.005 | 0.432 |
| sphere | 3920 | f32 | 0.605 | 0.430 | 0.588 | 0.018 | 0.010 | 1.671 |
| horn-like | 1904 | f32 | 0.212 | 0.018 | 0.084 | 0.005 | 0.004 | 0.324 |
| horn-like | 4000 | f32 | 0.723 | 0.061 | 0.693 | 0.018 | 0.011 | 1.520 |
| horn-like | 7616 | f32 | 2.044 | 0.199 | 3.628 | 0.038 | 0.018 | 5.984 |

These bodies have small `kh`, so the large-element quadrature is not active.
Compared with the first version, they only gain from the faster `sin_cos`,
about 10–20% on assembly.

The machine was shared with other jobs. LU times for N ≈ 1–2k fluctuated 2–5×
between runs; the best observed were 0.038 s for N = 980 and 0.14–0.17 s for
N = 2000 (f64). Large LUs run at about 150 GFLOP/s.

Setup (`PreparedProblem::new`: validation, geometry and the static `K'`
correction table) is paid once per sweep:

| body | N | setup (s) |
|---|---|---|
| sphere | 980 | 0.06 |
| sphere | 2000 | 0.16 |
| sphere | 3920 | 0.24 |
| horn-like | 1904 | 0.26 |
| horn-like | 4000 | 0.58 |
| horn-like | 7616 | 1.1 |

Symmetry gives roughly ¼ assembly and 1/64 LU for XY: 2048 → 512 unknowns
takes assembly 0.28 → 0.06 s and LU 0.29 → 0.01–0.04 s.

Matrix memory is 16·N² bytes for f64, about 0.93 GB at N = 7616; f32 halves
it.

### 4b. Studio waveguide meshes (full sweeps)

This is what the studio runs: `horn-bem` CLI, f32, H and V arcs at 2 m in 5°
steps (146 points).

- The mesh comes from `horn-cli wg bem "preset:…" --tier …`, converted as in
  `python/waveopt_studio/rust_bem.py`.
- The quick tier has 16 frequencies from 400 Hz to 16 kHz; the full tier has
  32 from 250 Hz to 20 kHz.
- The quick meshes have coarse enclosure elements: 11–77 mm, median 26 mm,
  so `kh` reaches 22 at 16 kHz.
- Measured on the 6-CPU sandbox.

Round OS 90°, quick tier (528 triangles, XY), wall time for the whole sweep:

| Version | Sweep time | Per frequency | Speed-up |
|---|---|---|---|
| before (subdivide to `kh_leaf ≤ 1.5`, one frequency at a time, libm `sin_cos`) | 29.3 s | 1.83 s | 1× |
| + oscillation-adapted rule for large elements | 5.6 s | 0.35 s | 5.3× |
| + concurrent frequencies | 3.4 s | 0.21 s | 8.6× |
| + inlined `sin_cos` (current) | **2.6 s** | **0.16 s** | **11×** |

In the "before" sweep, the 16 kHz frequency alone took 11.6 s: 9.3 s
assembly and 2.3 s field.

Accuracy against the "before" output over all 146 points × 16 frequencies:

- max |ΔL| = 6e-4 dB;
- max |ΔZ|/|Z| = 7e-7.

The test `tests/waveguide_regression.rs` replays this sweep. It asserts that
the result stays within 0.3 dB and 1% in Z of the stored "before" output, and
that the sweep takes under 0.5 s per frequency in release builds; set
`HORN_BEM_SKIP_PERF=1` to skip the timing assertion.

`scripts/dev/bench_solvers.py rust <tier>` gave these end-to-end studio job
times (`solve_s`, current code):

| Preset | Tier | Triangles | Symmetry | Frequencies | `solve_s` |
|---|---|---|---|---|---|
| Tritonia-like 180×156 | quick | 604 | xy | 16 | 3.0 s |
| Round OS 90° | quick | 528 | xy | 16 | 2.5 s |
| Six-petal flower | quick | 610 | xy | 16 | 3.1 s |
| Vortex (twisted creases) | quick | 2460 | off | 16 | 13.1 s |
| Tritonia-like 180×156 | full | 1484 | xy | 32 | 23.2 s |
| Round OS 90° | full | 1306 | xy | 32 | 19.1 s |
| Six-petal flower | full | 1476 | xy | 32 | 23.2 s |
| Vortex (twisted creases) | full | 6134 | off | 32 | 168.5 s |

The quick tier took 22–27 s per preset before the change.

The BEAT cross-check (`scripts/dev/cross_check.py Round full`) is unchanged
after the speed-up. Polar RMS differences are 0.03–0.54 dB, on-axis
differences 0.10–0.33 dB, and |Z| differences 0.7–2.8% (500 Hz – 12 kHz).

## 5. API summary

```rust
pub struct BemMesh { pub vertices: Vec<[f64;3]>, pub triangles: Vec<[u32;3]>, pub tags: Vec<u32> }
pub enum Symmetry { Off, X, XY }
pub enum Precision { F64, F32 }
pub struct QuadratureOptions { far_ratio, near_ratio, max_depth, max_kh_far, max_kh_leaf,
                               self_angular_order, kp_element_average, kp_average_depth }
pub struct SolveOptions { symmetry, sound_speed, density, precision, quadrature, burton_miller,
                          compute_surface_pressure, snap_tolerance, allow_open_edges,
                          reference_radius: Option<f64>, coupling_ramp: [f64; 2],
                          parallel_frequencies_max_n: usize }   // all Default
pub struct Problem { mesh, velocities: HashMap<u32, Complex64>,
                     element_velocities: Option<Vec<Complex64>>, observation_points: Vec<[f64;3]> }

PreparedProblem::new(problem, options) -> Result<PreparedProblem, BemError>
solve_frequency(&prep, f_hz) -> Result<FrequencyResult, BemError>
solve_frequency_with_velocities(&prep, f_hz, &[Complex64]) -> Result<FrequencyResult, BemError>
solve_sweep(&prep, &freqs, |r: &FrequencyResult| ...) -> Result<Vec<FrequencyResult>, BemError>
    // small N: several frequencies run concurrently; callback still in input order

pub struct FrequencyResult { frequency_hz, wavenumber, pressure_at_points: Vec<Complex64>,
    impedance_by_tag: BTreeMap<u32, Complex64>, force_by_tag: BTreeMap<u32, Complex64>,
    radiated_power: f64, surface_pressure: Option<Vec<Complex64>>, num_unknowns, timings: Timings }
pub struct Timings { assembly_s, rhs_s, lu_s, solve_s, field_s, total_s }
```

Other public items:

- `horn_bem::testing` has the mesh generators (`icosphere`, `octasphere`,
  `revolve_profile`, `recessed_cylinder`, `restrict_to_symmetry`) and the
  analytic solutions.
- `debug_operators` (doc-hidden) returns the dense `V`, `K`, `K'` and `W` for
  diagnostics.

All inputs and outputs are serde types, and complex numbers serialise as
`[re, im]`.

## 6. JSON CLI (`horn-bem`)

```
horn-bem [INPUT.json | -] [--threads N]      # stdin if no file or "-"
```

Input:

```json
{
  "mesh": { "vertices": [[x,y,z], ...], "triangles": [[i,j,k], ...], "tags": [1, 1, 2, ...] },
  "velocities": { "2": [1.0, 0.0] },
  "element_velocities": null,
  "observation_points": [[0, 0, 1], [0.5, 0, 0.866]],
  "frequencies": [200, 500, 1000],
  "options": { "symmetry": "XY", "precision": "f64", "sound_speed": 343, "density": 1.21,
               "compute_surface_pressure": false }
}
```

- `velocities`, `element_velocities`, `observation_points` and `options` are
  optional.
- `element_velocities_by_frequency` optionally supplies one complex velocity
  vector per frequency, in original mesh triangle order: shape
  `[frequency][triangle][real, imaginary]`. It overrides tag velocities and
  cannot be combined with constant `element_velocities`. Rows are validated
  before solving. This enables structural FEM wall-velocity sweeps with a
  single prepared mesh; results are emitted in input frequency order.
- Every field of `options` (and `options.quadrature`) has a default, and
  unknown fields are rejected at every level, so typos fail loudly.
- Symmetry and precision accept `"Off"`/`"off"`/`"none"`, `"X"`/`"x"`,
  `"XY"`/`"xy"`, `"F64"`/`"f64"` and `"F32"`/`"f32"`.

Output: one JSON object per frequency on stdout, flushed after each line:

```json
{"frequency_hz":1000.0,"wavenumber":18.32,"pressure_at_points":[[re,im],...],
 "impedance_by_tag":{"2":[re,im]},"force_by_tag":{"1":[re,im],"2":[re,im]},
 "radiated_power":0.123,"num_unknowns":608,
 "timings":{"assembly_s":0.04,"rhs_s":0.003,"lu_s":0.01,"solve_s":0.001,"field_s":0.001,"total_s":0.06}}
```

A summary line goes to stderr.

On failure, stdout gets a single `{"error": "..."}` line and the exit code is
1. Usage errors exit with 2.

## 7. Known limitations

- **Element order:** piecewise-constant collocation converges at O(h). Use at
  least 6–8 elements per wavelength at the highest frequency. Phase error grows
  slowly with `ka`: 0.5° at `ka = 5` with 2000 elements on the sphere.
- **Sharp edges:** where Burton–Miller is active (`kR > 1`), BM and plain CBIE
  results on the edgy horn-like body differ by about 1% in Z with 608
  unknowns. The difference shrinks with refinement. Galerkin P1 (BEAT) handles
  edges more gracefully.
- **Thin plates as slabs:** thin rigid plates (acoustic lenses) work as
  separate closed slabs. With faces 1.5–4.5 mm apart and elements up to 6×
  the thickness, `thin_slab_beside_interior_source` reproduces an exact
  field within 0.05 dB / 0.4°, in f32 as well as f64.
- **Closed bodies only:** zero-thickness shells, open baffles and
  infinite-baffle half-space Green's functions are not supported.
  `allow_open_edges` only disables the check.
- **Symmetric excitation only:** symmetry modes assume velocities and solutions
  that are even about the planes. Antisymmetric excitations would need a sign
  per image, which is not implemented.
- **Impedance normalisation:** `impedance_by_tag` uses the tag's uniform
  velocity from `velocities`. For non-uniform `element_velocities`, use
  `force_by_tag`, `radiated_power` or `surface_pressure` instead.
- **One excitation per solve:** several independent drivers need one solve
  each, and the LU is not reused across right-hand sides yet.
- **Dense O(N²) memory and O(N³) LU:** practical up to about 10k unknowns in
  f64 (1.6 GB) on this machine. Use symmetry and/or f32 beyond that. No fast
  multipole or H-matrix.
- **Field points on the surface:** points must lie off the surface. Points
  down to about 0.2·h from it are accurate, and closer points degrade once the
  subdivision depth limit is reached.
- **Low-frequency coupling ramp:** below `kR = 1` the solver is pure CBIE by
  design (see §2). Fictitious frequencies cannot occur there, but this is a
  deviation from textbook Burton–Miller. Set `coupling_ramp: [0, 0]` for the
  classic behaviour.
