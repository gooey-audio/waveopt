//! Geometry preparation, Burton–Miller assembly, dense LU and post-processing.

use crate::geom::*;
use crate::integrate::*;
use crate::mesh::{validate_mesh, Element};
use crate::types::*;
use num_complex::{Complex32, Complex64 as C};
use rayon::prelude::*;
use std::collections::{BTreeMap, HashMap};
use web_time::Instant;

/// A validated problem with all frequency-independent geometry precomputed
/// (element centroids, normals, areas, diameters, quadrature points,
/// reflection set). Reuse it for every frequency of a sweep.
#[derive(Clone, Debug)]
pub struct PreparedProblem {
    mesh: BemMesh,
    elements: Vec<Element>,
    centroids: Vec<V3>,
    normals: Vec<V3>,
    tags: Vec<u32>,
    element_velocity: Vec<C>,
    tag_velocity: HashMap<u32, C>,
    observation_points: Vec<V3>,
    options: SolveOptions,
    reflections: Vec<V3>,
    /// Per collocation row: `(j, image, Δ)` with
    /// `Δ = avg_{e_i} K'₀_j − K'₀_j(x_i)` (static adjoint double layer,
    /// see `integrate::averaged_kp_static`).
    kp_correction: Vec<Vec<(u32, u8, f64)>>,
    /// Reference radius `R` for the coupling ramp.
    reference_radius: f64,
    setup_s: f64,
    x_parity: bool,
}

impl PreparedProblem {
    /// Validate the mesh (degenerate triangles, orientation, closedness,
    /// symmetry-plane side; vertices within `snap_tolerance × bbox diagonal`
    /// of an active plane are snapped onto it) and precompute geometry.
    pub fn new(problem: Problem, options: SolveOptions) -> Result<Self, BemError> {
        let t0 = Instant::now();
        check_options(&options)?;
        let mesh = validate_mesh(
            &problem.mesh,
            options.symmetry,
            options.snap_tolerance,
            options.allow_open_edges,
        )?;
        let nt = mesh.triangles.len();
        for (tag, v) in &problem.velocities {
            if !(v.re.is_finite() && v.im.is_finite()) {
                return Err(BemError::InvalidInput(format!(
                    "velocity of tag {tag} is not finite"
                )));
            }
        }
        let element_velocity = match &problem.element_velocities {
            Some(ev) => {
                if ev.len() != nt {
                    return Err(BemError::ElementVelocityCount {
                        got: ev.len(),
                        expected: nt,
                    });
                }
                if ev.iter().any(|v| !(v.re.is_finite() && v.im.is_finite())) {
                    return Err(BemError::InvalidInput(
                        "element_velocities contains non-finite values".into(),
                    ));
                }
                ev.clone()
            }
            None => mesh
                .tags
                .iter()
                .map(|t| {
                    problem
                        .velocities
                        .get(t)
                        .copied()
                        .unwrap_or(C::new(0.0, 0.0))
                })
                .collect(),
        };
        for (i, p) in problem.observation_points.iter().enumerate() {
            if !p.iter().all(|c| c.is_finite()) {
                return Err(BemError::InvalidInput(format!(
                    "observation point {i} is not finite"
                )));
            }
        }
        let elements: Vec<Element> = mesh
            .triangles
            .par_iter()
            .map(|t| Element::new(t.map(|i| mesh.vertices[i as usize])))
            .collect();
        let centroids: Vec<V3> = elements.iter().map(|e| e.c).collect();
        let normals: Vec<V3> = elements.iter().map(|e| e.n).collect();
        let reflections = options.symmetry.reflections();
        let kp_correction = if options.quadrature.kp_element_average {
            kp_corrections(&elements, &reflections, &options.quadrature)
        } else {
            vec![Vec::new(); elements.len()]
        };
        let reference_radius = match options.reference_radius {
            Some(r) => r,
            None => full_body_radius(&mesh, options.symmetry),
        };
        Ok(Self {
            reference_radius,
            tags: mesh.tags.clone(),
            mesh,
            elements,
            centroids,
            normals,
            element_velocity,
            tag_velocity: problem.velocities,
            observation_points: problem.observation_points,
            reflections,
            kp_correction,
            options,
            x_parity: false,
            setup_s: t0.elapsed().as_secs_f64(),
        })
    }

    /// Factor the even and odd blocks of an exactly mirrored *full* mesh.
    /// Triangle i + N/2 must be the X reflection of triangle i with its
    /// last two corners exchanged. Tags and velocities can differ freely.
    /// The returned fields, surface ordering, force and power stay full.
    pub fn with_x_parity(mut self) -> Result<Self, BemError> {
        let n = self.num_unknowns();
        let (right, left) = self.elements.split_at(n / 2);
        let paired = self.options.symmetry == Symmetry::Off
            && n.is_multiple_of(2)
            && right.iter().zip(left).all(|(a, b)| {
                let [p, q, r] = a.v.map(|[x, y, z]| [-x, y, z]);
                b.v == [p, r, q]
            });
        if !paired {
            return Err(BemError::InvalidInput(
                "X parity requires a full mesh in exactly mirrored triangle order".into(),
            ));
        }
        self.x_parity = true;
        Ok(self)
    }

    /// Number of unknowns (triangles of the reduced mesh).
    pub fn num_unknowns(&self) -> usize {
        self.elements.len()
    }
    /// The validated (snapped) mesh.
    pub fn mesh(&self) -> &BemMesh {
        &self.mesh
    }
    pub fn options(&self) -> &SolveOptions {
        &self.options
    }
    /// Element centroids (collocation points).
    pub fn centroids(&self) -> &[[f64; 3]] {
        &self.centroids
    }
    /// Unit outward normals per element.
    pub fn normals(&self) -> &[[f64; 3]] {
        &self.normals
    }
    /// Element areas (m²).
    pub fn areas(&self) -> Vec<f64> {
        self.elements.iter().map(|e| e.area).collect()
    }

    /// Uniform normal velocity on one tag, zero elsewhere, for a prescribed
    /// volume velocity (m³/s) across the full, symmetry-expanded patch.
    /// Use one vector per independent piston with [`solve_sweep_multi`].
    /// Mirrored images always move together, so use a full mesh for a stereo pair.
    pub fn volume_velocity_excitation(&self, tag: u32, flow: C) -> Result<Vec<C>, BemError> {
        let area = self
            .elements
            .iter()
            .zip(&self.tags)
            .filter(|(_, &t)| t == tag)
            .map(|(e, _)| e.area)
            .sum::<f64>()
            * self.options.symmetry.factor();
        if area <= 0.0 {
            return Err(BemError::InvalidInput(format!("no surface for tag {tag}")));
        }
        let velocity = flow / area;
        if !velocity.is_finite() {
            return Err(BemError::InvalidInput(format!(
                "non-finite velocity for tag {tag}"
            )));
        }
        Ok(self
            .tags
            .iter()
            .map(|&t| if t == tag { velocity } else { C::default() })
            .collect())
    }

    /// Normal velocity per element used as Neumann data by `solve_frequency`.
    pub fn element_velocities(&self) -> &[C] {
        &self.element_velocity
    }
    pub fn observation_points(&self) -> &[[f64; 3]] {
        &self.observation_points
    }
    /// Seconds spent in validation and geometry preprocessing.
    /// Reference radius `R` used by the Burton–Miller coupling ramp.
    pub fn reference_radius(&self) -> f64 {
        self.reference_radius
    }
    pub fn setup_seconds(&self) -> f64 {
        self.setup_s
    }
}

/// Smooth step `s(kR)` of the Burton–Miller coupling (cubic Hermite).
pub(crate) fn coupling_ramp(kr: f64, ramp: [f64; 2]) -> f64 {
    let [a, b] = ramp;
    if kr >= b {
        1.0
    } else if kr <= a {
        0.0
    } else {
        let t = (kr - a) / (b - a);
        t * t * (3.0 - 2.0 * t)
    }
}

/// Half the bounding-box diagonal of the symmetry-expanded body (radius of
/// a ball containing it).
fn full_body_radius(mesh: &BemMesh, sym: Symmetry) -> f64 {
    let mut lo = [f64::INFINITY; 3];
    let mut hi = [f64::NEG_INFINITY; 3];
    for t in &mesh.triangles {
        for &v in t {
            let p = mesh.vertices[v as usize];
            for d in 0..3 {
                lo[d] = lo[d].min(p[d]);
                hi[d] = hi[d].max(p[d]);
            }
        }
    }
    let mirrored: &[usize] = match sym {
        Symmetry::Off => &[],
        Symmetry::X => &[0],
        Symmetry::XY => &[0, 1],
    };
    for &d in mirrored {
        lo[d] = -hi[d];
    }
    0.5 * norm(sub(hi, lo))
}

/// Precompute the static element-averaging correction of `K'` for all
/// near pairs (frequency independent).
fn kp_corrections(
    elements: &[Element],
    reflections: &[V3],
    q: &QuadratureOptions,
) -> Vec<Vec<(u32, u8, f64)>> {
    elements
        .par_iter()
        .enumerate()
        .map(|(i, ei)| {
            let mut row = Vec::new();
            for (ri, refl) in reflections.iter().enumerate() {
                let x = mul(ei.c, *refl);
                let nx = mul(ei.n, *refl);
                let t = target_triangle(ei, *refl);
                for (j, ej) in elements.iter().enumerate() {
                    if ri == 0 && i == j {
                        continue; // K'_ii = 0 on a flat element, also on average
                    }
                    if dist(x, ej.c) >= q.far_ratio * ej.h.max(ei.h) {
                        continue;
                    }
                    let avg = averaged_kp_static(&t, ej, q.near_ratio, q.kp_average_depth);
                    let col = integrate_element::<MODE_RHS>(ej, x, nx, 0.0, q, &[]).kp.re;
                    row.push((j as u32, ri as u8, avg - col));
                }
            }
            row
        })
        .collect()
}

fn check_options(o: &SolveOptions) -> Result<(), BemError> {
    let bad = |m: &str| Err(BemError::InvalidInput(m.to_string()));
    if !(o.sound_speed.is_finite() && o.sound_speed > 0.0) {
        return bad("sound_speed must be > 0");
    }
    if !(o.density.is_finite() && o.density > 0.0) {
        return bad("density must be > 0");
    }
    let q = &o.quadrature;
    if !(q.near_ratio > 0.0 && q.far_ratio >= q.near_ratio) {
        return bad("quadrature: need 0 < near_ratio <= far_ratio");
    }
    if !(q.max_kh_far > 0.0 && q.max_kh_leaf > 0.0) {
        return bad("quadrature: max_kh_far and max_kh_leaf must be > 0");
    }
    if q.self_angular_order < 2 || q.max_depth > 20 {
        return bad("quadrature: self_angular_order >= 2 and max_depth <= 20 required");
    }
    if let Some(r) = o.reference_radius {
        if !(r.is_finite() && r > 0.0) {
            return bad("reference_radius must be > 0");
        }
    }
    let [r0, r1] = o.coupling_ramp;
    if !(r0.is_finite() && r1.is_finite() && 0.0 <= r0 && r0 <= r1) {
        return bad("coupling_ramp must satisfy 0 <= start <= end");
    }
    if !(o.snap_tolerance >= 0.0 && o.snap_tolerance < 0.1) {
        return bad("snap_tolerance must be in [0, 0.1)");
    }
    Ok(())
}

/// Matrix scalar type (complex f64 or complex f32).
trait Scalar: faer::traits::ComplexField + Copy + Send + Sync + 'static {
    fn from_c64(c: C) -> Self;
    fn to_c64(self) -> C;
}
impl Scalar for C {
    #[inline(always)]
    fn from_c64(c: C) -> Self {
        c
    }
    #[inline(always)]
    fn to_c64(self) -> C {
        self
    }
}
impl Scalar for Complex32 {
    #[inline(always)]
    fn from_c64(c: C) -> Self {
        Complex32::new(c.re as f32, c.im as f32)
    }
    #[inline(always)]
    fn to_c64(self) -> C {
        C::new(self.re as f64, self.im as f64)
    }
}

/// Solve one frequency with the Neumann data from the problem's velocities.
pub fn solve_frequency(prep: &PreparedProblem, f_hz: f64) -> Result<FrequencyResult, BemError> {
    solve_frequency_with_velocities(prep, f_hz, &prep.element_velocity)
}

/// Solve one frequency with explicit per-element normal velocities (m/s),
/// overriding the problem's velocities (e.g. for frequency-dependent data).
pub fn solve_frequency_with_velocities(
    prep: &PreparedProblem,
    f_hz: f64,
    element_velocities: &[C],
) -> Result<FrequencyResult, BemError> {
    solve_impl(prep, f_hz, element_velocities, default_par())
}

/// All threads for the LU; sequential where threads are unavailable (wasm32).
fn default_par() -> faer::Par {
    #[cfg(not(target_arch = "wasm32"))]
    return faer::Par::rayon(0);
    #[cfg(target_arch = "wasm32")]
    return faer::Par::Seq;
}

fn solve_impl(
    prep: &PreparedProblem,
    f_hz: f64,
    element_velocities: &[C],
    lu_par: faer::Par,
) -> Result<FrequencyResult, BemError> {
    let mut r = solve_impl_multi(prep, f_hz, &[element_velocities], lu_par)?;
    Ok(r.remove(0))
}

/// Solve one frequency for several excitations (per-element normal
/// velocities, m/s) sharing one assembly and LU per matrix block.
///
/// Returns one result per excitation, in order. Each result's `timings`
/// carry the shared assembly and LU times plus its own right-hand side,
/// substitution and field times (shared field work is split equally).
/// `total_s` is the whole frequency.
/// `impedance_by_tag` uses the problem's per-tag velocities as for
/// [`solve_frequency_with_velocities`] (empty when the problem has none).
pub fn solve_frequency_multi(
    prep: &PreparedProblem,
    f_hz: f64,
    excitations: &[Vec<C>],
) -> Result<Vec<FrequencyResult>, BemError> {
    let ex: Vec<&[C]> = excitations.iter().map(|e| e.as_slice()).collect();
    solve_impl_multi(prep, f_hz, &ex, default_par())
}

fn solve_impl_multi(
    prep: &PreparedProblem,
    f_hz: f64,
    excitations: &[&[C]],
    lu_par: faer::Par,
) -> Result<Vec<FrequencyResult>, BemError> {
    let t_total = Instant::now();
    if !(f_hz.is_finite() && f_hz > 0.0) {
        return Err(BemError::InvalidFrequency(f_hz));
    }
    let n = prep.num_unknowns();
    if excitations.is_empty() {
        return Err(BemError::InvalidInput("no excitations".into()));
    }
    for ev in excitations {
        if ev.len() != n {
            return Err(BemError::ElementVelocityCount {
                got: ev.len(),
                expected: n,
            });
        }
        if ev.iter().any(|v| !(v.re.is_finite() && v.im.is_finite())) {
            return Err(BemError::InvalidInput(
                "excitation velocities must be finite".into(),
            ));
        }
    }
    let o = &prep.options;
    let omega = 2.0 * std::f64::consts::PI * f_hz;
    let k = omega / o.sound_speed;
    // Burton–Miller coupling for exp(+iωt): α = -i s(kR)/k, the complex
    // conjugate of the usual i/k for exp(-iωt), ramped in below kR = 2.5
    // (no fictitious resonance can exist below kR = π).
    let alpha = if o.burton_miller {
        C::new(
            0.0,
            -coupling_ramp(k * prep.reference_radius, o.coupling_ramp) / k,
        )
    } else {
        C::new(0.0, 0.0)
    };
    // Neumann data ∂p/∂n = -iωρ v_n, per excitation.
    let qs: Vec<Vec<C>> = excitations
        .iter()
        .map(|ev| ev.iter().map(|v| C::new(0.0, -omega * o.density) * v).collect())
        .collect();

    let mut shared = Timings::default();
    // Frequency-dependent quadrature for elements that are large compared
    // with the wavelength (computed once per frequency, shared by matrix,
    // RHS and field).
    let t = Instant::now();
    let osc: Vec<Vec<(V3, f64)>> = prep
        .elements
        .par_iter()
        .map(|e| oscillatory_rule(e, k, &o.quadrature))
        .collect();
    let osc_s = t.elapsed().as_secs_f64();
    let (ps, per) = match o.precision {
        Precision::F64 => solve_typed::<C>(prep, k, alpha, &qs, &osc, lu_par, &mut shared),
        Precision::F32 => solve_typed::<Complex32>(prep, k, alpha, &qs, &osc, lu_par, &mut shared),
    };
    shared.assembly_s += osc_s;
    if ps.iter().flatten().any(|z| !z.is_finite()) {
        return Err(BemError::SingularSystem(f_hz));
    }
    let t = Instant::now();
    let fields = evaluate_fields(prep, k, &ps, &qs, &osc);
    shared.field_s = t.elapsed().as_secs_f64() / ps.len() as f64;
    let factor = o.symmetry.factor();
    let mut out = Vec::with_capacity(excitations.len());
    for (e, ((p, (rhs_s, solve_s)), pressure_at_points)) in
        ps.into_iter().zip(per).zip(fields).enumerate()
    {
        let ev = excitations[e];

        // Integrated quantities over the full (symmetry-expanded) body.
        let mut force_by_tag: BTreeMap<u32, C> = BTreeMap::new();
        let mut power = 0.0;
        for (j, el) in prep.elements.iter().enumerate() {
            *force_by_tag.entry(prep.tags[j]).or_insert(C::new(0.0, 0.0)) += p[j] * el.area * factor;
            power += 0.5 * factor * el.area * (p[j] * ev[j].conj()).re;
        }
        let mut impedance_by_tag = BTreeMap::new();
        for (tag, f) in &force_by_tag {
            if let Some(v) = prep.tag_velocity.get(tag) {
                if v.norm() > 0.0 {
                    impedance_by_tag.insert(*tag, f / v);
                }
            }
        }
        out.push(FrequencyResult {
            frequency_hz: f_hz,
            wavenumber: k,
            pressure_at_points,
            impedance_by_tag,
            force_by_tag,
            radiated_power: power,
            surface_pressure: if o.compute_surface_pressure {
                Some(p)
            } else {
                None
            },
            num_unknowns: n,
            timings: Timings {
                rhs_s,
                solve_s,
                ..shared
            },
        });
    }
    let total_s = t_total.elapsed().as_secs_f64();
    for r in &mut out {
        r.timings.total_s = total_s;
    }
    Ok(out)
}

/// Solve a list of frequencies, invoking `callback` with each result in
/// input order. Stops at the first error.
///
/// Small problems (`N ≤ SolveOptions::parallel_frequencies_max_n` and enough
/// memory for one matrix per thread) solve several frequencies
/// concurrently: per-frequency work at a few hundred unknowns does not keep
/// all cores busy (LU and the many small near-field tasks scale poorly), so
/// running frequencies side by side (sequential LU, nested rayon assembly)
/// is faster. Results are still delivered in order as soon as all earlier
/// frequencies are done. Larger problems solve one frequency at a time
/// with all threads.
pub fn solve_sweep<F: FnMut(&FrequencyResult)>(
    prep: &PreparedProblem,
    frequencies: &[f64],
    mut callback: F,
) -> Result<Vec<FrequencyResult>, BemError> {
    sweep_with(prep, frequencies, |f, par| solve_impl(prep, f, &prep.element_velocity, par), |r| callback(r))
}

/// [`solve_sweep`] for several excitations: every frequency is assembled
/// and factorised once and solved for each excitation (see
/// [`solve_frequency_multi`]). `callback` receives each frequency's results
/// (one per excitation) in input order.
pub fn solve_sweep_multi<F: FnMut(&[FrequencyResult])>(
    prep: &PreparedProblem,
    frequencies: &[f64],
    excitations: &[Vec<C>],
    mut callback: F,
) -> Result<Vec<Vec<FrequencyResult>>, BemError> {
    let ex: Vec<&[C]> = excitations.iter().map(|e| e.as_slice()).collect();
    sweep_with(prep, frequencies, |f, par| solve_impl_multi(prep, f, &ex, par), |r| callback(r))
}

/// How [`solve_sweep_multi_planned`] spreads a sweep over the cores:
/// `concurrency` frequencies are solved at the same time (each holds its
/// own dense matrix), and each LU uses `lu_threads` threads. Matrix
/// assembly, right-hand sides and field evaluation always share the whole
/// rayon pool.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct SweepPlan {
    pub concurrency: usize,
    pub lu_threads: usize,
}

impl SweepPlan {
    /// Matrix storage per frequency, including both blocks for X parity.
    pub fn matrix_bytes(prep: &PreparedProblem) -> usize {
        Self::matrix_bytes_for(prep.num_unknowns(), prep.options.precision, prep.x_parity)
    }

    /// Estimate storage before preparing a mesh. `n` is the full triangle
    /// count for X parity, or the reduced count for image symmetry.
    pub fn matrix_bytes_for(n: usize, precision: Precision, x_parity: bool) -> usize {
        let rows = if x_parity { n.div_ceil(2) } else { n };
        let bytes = match precision {
            Precision::F64 => 16,
            Precision::F32 => 8,
        };
        n.saturating_mul(rows).saturating_mul(bytes)
    }

    /// As many frequencies in flight as there are threads, limited by the
    /// number of frequencies and by `memory_bytes` (one matrix each, plus
    /// 15 % for factorisation scratch); the threads left over go to each LU.
    pub fn auto(prep: &PreparedProblem, n_freqs: usize, memory_bytes: usize) -> Self {
        let threads = rayon::current_num_threads().max(1);
        let per = (Self::matrix_bytes(prep) as f64 * 1.15).max(1.0);
        let fit = ((memory_bytes as f64 / per).floor() as usize).max(1);
        let concurrency = threads.min(n_freqs.max(1)).min(fit).max(1);
        Self { concurrency, lu_threads: (threads / concurrency).max(1) }
    }
}

/// [`solve_sweep_multi`] with an explicit [`SweepPlan`]. Frequencies are
/// handed out to `plan.concurrency` workers in input order as each one
/// frees up (no batches), and `callback` still sees them in input order.
pub fn solve_sweep_multi_planned<F: FnMut(&[FrequencyResult])>(
    prep: &PreparedProblem,
    frequencies: &[f64],
    excitations: &[Vec<C>],
    plan: SweepPlan,
    mut callback: F,
) -> Result<Vec<Vec<FrequencyResult>>, BemError> {
    let ex: Vec<&[C]> = excitations.iter().map(|e| e.as_slice()).collect();
    let par = lu_par(plan.lu_threads);
    let solve = |f: f64| solve_impl_multi(prep, f, &ex, par);
    let mut out = Vec::with_capacity(frequencies.len());
    if plan.concurrency <= 1 || frequencies.len() <= 1 || cfg!(target_arch = "wasm32") {
        for &f in frequencies {
            let r = solve(f)?;
            callback(&r);
            out.push(r);
        }
        return Ok(out);
    }
    #[cfg(target_arch = "wasm32")]
    unreachable!();
    #[cfg(not(target_arch = "wasm32"))]
    {
        use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
        let next_job = AtomicUsize::new(0);
        let stop = AtomicBool::new(false);
        std::thread::scope(|scope| {
            let (tx, rx) = std::sync::mpsc::channel();
            let workers = plan.concurrency.min(frequencies.len());
            let (next_job, stop_ref, solve) = (&next_job, &stop, &solve);
            // Workers run on the rayon pool (no oversubscription); their
            // nested assembly and LU work is shared by work stealing.
            scope.spawn(move || {
                rayon::scope(|rs| {
                    for _ in 0..workers {
                        let tx = tx.clone();
                        rs.spawn(move |_| loop {
                            if stop_ref.load(Ordering::Relaxed) {
                                return;
                            }
                            let i = next_job.fetch_add(1, Ordering::Relaxed);
                            let Some(&f) = frequencies.get(i) else { return };
                            if tx.send((i, solve(f))).is_err() {
                                return;
                            }
                        });
                    }
                });
            });
            let mut pending: BTreeMap<usize, Result<Vec<FrequencyResult>, BemError>> = BTreeMap::new();
            let mut next = 0;
            for (i, r) in rx {
                pending.insert(i, r);
                while let Some(r) = pending.remove(&next) {
                    match r {
                        Ok(r) => {
                            callback(&r);
                            out.push(r);
                        }
                        Err(e) => {
                            stop.store(true, Ordering::Relaxed);
                            return Err(e);
                        }
                    }
                    next += 1;
                }
            }
            Ok(out)
        })
    }
}

/// LU parallelism for `threads` threads (sequential on wasm32).
fn lu_par(threads: usize) -> faer::Par {
    #[cfg(not(target_arch = "wasm32"))]
    return if threads <= 1 { faer::Par::Seq } else { faer::Par::rayon(threads) };
    #[cfg(target_arch = "wasm32")]
    {
        let _ = threads;
        faer::Par::Seq
    }
}

/// Whether [`solve_sweep`] runs frequencies side by side.
fn sweep_parallel(prep: &PreparedProblem, n_freqs: usize) -> bool {
    let n = prep.num_unknowns();
    let threads = rayon::current_num_threads();
    let matrix_bytes = SweepPlan::matrix_bytes(prep);
    let parallel = n_freqs > 1
        && threads > 1
        && n <= prep.options.parallel_frequencies_max_n
        && matrix_bytes.saturating_mul(threads) <= PARALLEL_SWEEP_MEMORY;
    // wasm32 has no threads: always one frequency at a time.
    parallel && !cfg!(target_arch = "wasm32")
}

fn sweep_with<R: Send, S, F>(
    prep: &PreparedProblem,
    frequencies: &[f64],
    solve: S,
    mut callback: F,
) -> Result<Vec<R>, BemError>
where
    S: Fn(f64, faer::Par) -> Result<R, BemError> + Sync,
    F: FnMut(&R),
{
    let mut out = Vec::with_capacity(frequencies.len());
    if !sweep_parallel(prep, frequencies.len()) {
        for &f in frequencies {
            let r = solve(f, default_par())?;
            callback(&r);
            out.push(r);
        }
        return Ok(out);
    }
    #[cfg(target_arch = "wasm32")]
    unreachable!();
    #[cfg(not(target_arch = "wasm32"))]
    return sweep_concurrent(frequencies, solve, callback, out);
}

#[cfg(not(target_arch = "wasm32"))]
fn sweep_concurrent<R: Send, S, F>(
    frequencies: &[f64],
    solve: S,
    mut callback: F,
    mut out: Vec<R>,
) -> Result<Vec<R>, BemError>
where
    S: Fn(f64, faer::Par) -> Result<R, BemError> + Sync,
    F: FnMut(&R),
{
    use std::sync::atomic::{AtomicBool, Ordering};
    let stop = AtomicBool::new(false);
    std::thread::scope(|scope| {
        let (tx, rx) = std::sync::mpsc::channel();
        let stop = &stop;
        let solve = &solve;
        scope.spawn(move || {
            frequencies
                .par_iter()
                .enumerate()
                .for_each_with(tx, |tx, (i, &f)| {
                    if stop.load(Ordering::Relaxed) {
                        return;
                    }
                    let _ = tx.send((i, solve(f, faer::Par::Seq)));
                });
        });
        let mut pending: BTreeMap<usize, Result<R, BemError>> = BTreeMap::new();
        let mut next = 0;
        for (i, r) in rx {
            pending.insert(i, r);
            while let Some(r) = pending.remove(&next) {
                match r {
                    Ok(r) => {
                        callback(&r);
                        out.push(r);
                    }
                    Err(e) => {
                        stop.store(true, Ordering::Relaxed);
                        return Err(e);
                    }
                }
                next += 1;
            }
        }
        Ok(out)
    })
}

/// Memory budget for concurrent per-frequency matrices in [`solve_sweep`].
const PARALLEL_SWEEP_MEMORY: usize = 2 << 30;

/// Assemble and factorise each block once, then solve every right-hand side.
/// Returns the surface pressures per excitation and, per excitation,
/// (rhs seconds, substitution seconds).
#[allow(clippy::type_complexity)]
fn solve_typed<T: Scalar>(
    prep: &PreparedProblem,
    k: f64,
    alpha: C,
    qs: &[Vec<C>],
    osc: &[Vec<(V3, f64)>],
    lu_par: faer::Par,
    timings: &mut Timings,
) -> (Vec<Vec<C>>, Vec<(f64, f64)>) {
    let n = prep.num_unknowns();
    let m = qs.len();
    let t = Instant::now();
    let (mut a, mut odd) = assemble_matrices::<T>(prep, k, alpha, osc);
    timings.assembly_s = t.elapsed().as_secs_f64();
    let mut rhs_s = Vec::with_capacity(m);
    let rows = if prep.x_parity { n / 2 } else { n };
    let mut b = Vec::with_capacity(rows * m);
    let mut odd_b = Vec::with_capacity((n - rows) * m);
    for q in qs {
        let t = Instant::now();
        let rhs = assemble_rhs(prep, k, alpha, q, osc);
        if prep.x_parity {
            for (&r, &l) in rhs[..rows].iter().zip(&rhs[rows..]) {
                b.push(T::from_c64((r + l) * 0.5));
                odd_b.push(T::from_c64((r - l) * 0.5));
            }
        } else {
            b.extend(rhs.into_iter().map(T::from_c64));
        }
        rhs_s.push(t.elapsed().as_secs_f64());
    }
    let (mut lu_s, mut solve_s) = lu_solve_in_place(&mut a, rows, &mut b, m, lu_par);
    if prep.x_parity {
        let (lu, solve) = lu_solve_in_place(&mut odd, rows, &mut odd_b, m, lu_par);
        lu_s += lu;
        solve_s += solve;
    }
    timings.lu_s = lu_s;
    let per = rhs_s.into_iter().map(|r| (r, solve_s / m as f64)).collect();
    let ps = b
        .chunks(rows)
        .enumerate()
        .map(|(i, even)| {
            if prep.x_parity {
                let cols = even.iter().zip(&odd_b[i * rows..(i + 1) * rows]);
                cols.clone()
                    .map(|(e, o)| e.to_c64() + o.to_c64())
                    .chain(cols.map(|(e, o)| e.to_c64() - o.to_c64()))
                    .collect()
            } else {
                even.iter().map(|x| x.to_c64()).collect()
            }
        })
        .collect();
    (ps, per)
}

/// Collocation at element centroids of the Burton–Miller equation
///
/// `(½ I - K - α W) p = -(V + α (½ I + K')) q`
///
/// with images for symmetry. Column-parallel (faer is column-major).
fn assemble_matrices<T: Scalar>(
    prep: &PreparedProblem,
    k: f64,
    alpha: C,
    osc: &[Vec<(V3, f64)>],
) -> (Vec<T>, Vec<T>) {
    let n = prep.num_unknowns();
    let q = &prep.options.quadrature;
    let column = |j: usize| {
        let el = &prep.elements[j];
        let (_, w_self) = self_integrals(el, k, q.self_angular_order);
        move |i: usize| {
            let mut acc = C::default();
            for (ri, refl) in prep.reflections.iter().enumerate() {
                if ri == 0 && i == j {
                    acc += C::new(0.5, 0.0) - alpha * w_self;
                    continue;
                }
                let x = mul(prep.centroids[i], *refl);
                let nx = mul(prep.normals[i], *refl);
                let ints = integrate_element::<MODE_MATRIX>(el, x, nx, k, q, &osc[j]);
                acc -= ints.k + alpha * ints.w;
            }
            acc
        }
    };
    if !prep.x_parity {
        let mut full = vec![T::from_c64(C::default()); n * n];
        full.par_chunks_mut(n).enumerate().for_each(|(j, col)| {
            let entry = column(j);
            for (i, out) in col.iter_mut().enumerate() {
                *out = T::from_c64(entry(i));
            }
        });
        return (full, Vec::new());
    }

    // Mirrored order gives [A B; B A]. The first half of the columns
    // suffices for both blocks. Keep the full RHS (including averaged K'
    // corrections) to preserve independent complex boundary conditions.
    let half = n / 2;
    let mut even = vec![T::from_c64(C::default()); half * half];
    let mut odd = even.clone();
    even.par_chunks_mut(half)
        .zip(odd.par_chunks_mut(half))
        .enumerate()
        .for_each(|(j, (plus, minus))| {
            let entry = column(j);
            for i in 0..half {
                let a = entry(i);
                let b = entry(i + half);
                plus[i] = T::from_c64(a + b);
                minus[i] = T::from_c64(a - b);
            }
        });
    (even, odd)
}

fn assemble_rhs(
    prep: &PreparedProblem,
    k: f64,
    alpha: C,
    qn: &[C],
    osc: &[Vec<(V3, f64)>],
) -> Vec<C> {
    let n = prep.num_unknowns();
    let q = &prep.options.quadrature;
    let driven: Vec<usize> = (0..n).filter(|&j| qn[j].norm() > 0.0).collect();
    (0..n)
        .into_par_iter()
        .map(|i| {
            let mut acc = -alpha * 0.5 * qn[i];
            for (ri, refl) in prep.reflections.iter().enumerate() {
                let x = mul(prep.centroids[i], *refl);
                let nx = mul(prep.normals[i], *refl);
                for &j in &driven {
                    if ri == 0 && j == i {
                        let (v_self, _) =
                            self_integrals(&prep.elements[i], k, q.self_angular_order);
                        acc -= qn[i] * v_self;
                        continue;
                    }
                    let ints =
                        integrate_element::<MODE_RHS>(&prep.elements[j], x, nx, k, q, &osc[j]);
                    let kp = ints.kp;
                    acc -= qn[j] * (ints.v + alpha * kp);
                }
            }
            // Element-averaged static K' correction on near pairs.
            if alpha.norm() > 0.0 {
                for &(j, _ri, d) in &prep.kp_correction[i] {
                    acc -= alpha * qn[j as usize] * d;
                }
            }
            acc
        })
        .collect()
}

/// Vertices of element `el` reflected by `refl`, reordered to stay
/// counter-clockwise about the reflected normal.
fn target_triangle(el: &Element, refl: V3) -> [V3; 3] {
    let v = el.v.map(|p| mul(p, refl));
    if refl[0] * refl[1] * refl[2] < 0.0 {
        [v[0], v[2], v[1]]
    } else {
        v
    }
}

/// For dense observation grids reuse each field integral across all driven
/// patches. Only the pressure and Neumann coefficients change with the drive.
/// A single excitation or a short point list benefits from the original
/// element-parallel path below.
fn evaluate_fields(
    prep: &PreparedProblem,
    k: f64,
    ps: &[Vec<C>],
    qs: &[Vec<C>],
    osc: &[Vec<(V3, f64)>],
) -> Vec<Vec<C>> {
    let points = &prep.observation_points;
    if ps.len() == 1 || points.len() < 4 * rayon::current_num_threads() {
        return ps
            .iter()
            .zip(qs)
            .map(|(p, q)| evaluate_field(prep, k, p, q, osc, points))
            .collect();
    }
    let rows: Vec<Vec<C>> = points
        .par_iter()
        .map(|&x| {
            let mut row = vec![C::default(); ps.len()];
            for (j, el) in prep.elements.iter().enumerate() {
                for &refl in &prep.reflections {
                    let ints = integrate_element::<MODE_FIELD>(
                        el,
                        mul(x, refl),
                        [0.0; 3],
                        k,
                        &prep.options.quadrature,
                        &osc[j],
                    );
                    for (i, value) in row.iter_mut().enumerate() {
                        *value += ps[i][j] * ints.k - qs[i][j] * ints.v;
                    }
                }
            }
            row
        })
        .collect();
    (0..ps.len())
        .map(|i| rows.iter().map(|row| row[i]).collect())
        .collect()
}

/// Representation formula `p(x) = Σ_images Σ_j [p_j ∫ ∂G/∂n_y − q_j ∫ G]`.
fn evaluate_field(
    prep: &PreparedProblem,
    k: f64,
    p: &[C],
    qn: &[C],
    osc: &[Vec<(V3, f64)>],
    points: &[V3],
) -> Vec<C> {
    let n = prep.num_unknowns();
    let q = &prep.options.quadrature;
    let active: Vec<usize> = (0..n)
        .filter(|&j| p[j].norm() > 0.0 || qn[j].norm() > 0.0)
        .collect();
    let contrib = |x: V3, j: usize| -> C {
        let mut acc = C::new(0.0, 0.0);
        for refl in &prep.reflections {
            let xr = mul(x, *refl);
            let ints =
                integrate_element::<MODE_FIELD>(&prep.elements[j], xr, [0.0; 3], k, q, &osc[j]);
            acc += p[j] * ints.k - qn[j] * ints.v;
        }
        acc
    };
    if points.len() >= 4 * rayon::current_num_threads() {
        points
            .par_iter()
            .map(|&x| active.iter().map(|&j| contrib(x, j)).sum())
            .collect()
    } else {
        points
            .iter()
            .map(|&x| active.par_iter().map(|&j| contrib(x, j)).sum())
            .collect()
    }
}

/// In-place partial-pivoting LU (faer) followed by a solve for the `m`
/// right-hand sides in `b` (column-major, `n × m`).
/// Returns (lu seconds, solve seconds).
fn lu_solve_in_place<T: Scalar>(a: &mut [T], n: usize, b: &mut [T], m: usize, par: faer::Par) -> (f64, f64) {
    use faer::dyn_stack::{MemBuffer, MemStack};
    use faer::linalg::lu::partial_pivoting::{factor, solve};
    let t = Instant::now();
    let mut perm = vec![0usize; n];
    let mut perm_inv = vec![0usize; n];
    let mut mat = faer::MatMut::from_column_major_slice_mut(a, n, n);
    let mut buf = MemBuffer::new(factor::lu_in_place_scratch::<usize, T>(
        n,
        n,
        par,
        Default::default(),
    ));
    let (_, perm_ref) = factor::lu_in_place(
        mat.as_mut(),
        &mut perm,
        &mut perm_inv,
        par,
        MemStack::new(&mut buf),
        Default::default(),
    );
    let lu_s = t.elapsed().as_secs_f64();
    let t = Instant::now();
    let rhs = faer::MatMut::from_column_major_slice_mut(b, n, m);
    let mut buf2 = MemBuffer::new(solve::solve_in_place_scratch::<usize, T>(n, m, par));
    solve::solve_in_place_with_conj(
        mat.as_ref(),
        mat.as_ref(),
        perm_ref,
        faer::Conj::No,
        rhs,
        par,
        MemStack::new(&mut buf2),
    );
    (lu_s, t.elapsed().as_secs_f64())
}

/// Low-level access to the discrete boundary operators for diagnostics and
/// tests: returns the dense collocation matrices `(V, K, K', W)` (row-major,
/// `n×n`) of the reduced mesh including image contributions, without the
/// ½ free terms.
#[doc(hidden)]
pub fn debug_operators(prep: &PreparedProblem, k: f64) -> [Vec<C>; 4] {
    let n = prep.num_unknowns();
    let q = &prep.options.quadrature;
    let osc: Vec<Vec<(V3, f64)>> = prep
        .elements
        .iter()
        .map(|e| oscillatory_rule(e, k, q))
        .collect();
    let rows: Vec<Vec<Ints>> = (0..n)
        .into_par_iter()
        .map(|i| {
            (0..n)
                .map(|j| {
                    let mut s = Ints::default();
                    for (ri, refl) in prep.reflections.iter().enumerate() {
                        if ri == 0 && i == j {
                            let (v, w) = self_integrals(&prep.elements[i], k, q.self_angular_order);
                            s.v += v;
                            s.w += w;
                            continue;
                        }
                        let x = mul(prep.centroids[i], *refl);
                        let nx = mul(prep.normals[i], *refl);
                        let t =
                            integrate_element::<MODE_ALL>(&prep.elements[j], x, nx, k, q, &osc[j]);
                        s.v += t.v;
                        s.k += t.k;
                        s.kp += t.kp;
                        s.w += t.w;
                    }
                    s
                })
                .collect()
        })
        .collect();
    let flat = |f: fn(&Ints) -> C| rows.iter().flat_map(|r| r.iter().map(f)).collect();
    [flat(|s| s.v), flat(|s| s.k), flat(|s| s.kp), flat(|s| s.w)]
}
