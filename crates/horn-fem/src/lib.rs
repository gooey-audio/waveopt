//! horn-fem: structural vibration of rectangular loudspeaker cabinets.
//!
//! MITC4 Mindlin plate walls (isotropic or orthotropic, per-wall thickness
//! and material), axial tie braces and shelf/window braces, up to four
//! driver slots and four ports (or passive radiators) from the `horn-lem`
//! circuit plus extra point-force or motor excitations, and either a prescribed uniform box pressure or a coupled
//! rectangular cavity. Modal superposition: eigenmodes once (sparse
//! shift-invert Lanczos), then a small complex solve per frequency.
//!
//! Port of the studio's Python `plate_fem` / `vibroacoustics` (kept as
//! `vibro_reference.py` for parity tests). All phasors are RMS, exp(+jωt).
//! Shared by `horn-cli box vibration` (native) and `horn-fem-wasm`.

pub mod assembly;
pub mod cabinet;
pub mod cavity;
pub mod circuit;
pub mod eigen;
pub mod element;
pub mod io;
pub mod materials;
pub mod panel;
pub mod radiation_mesh;
pub mod response;
pub mod settings;

use horn_geometry::enclosure::EnclosureDesign;
use horn_lem::{Load, LemResponse};
use serde_json::{json, Value};

pub use response::Variant;
pub use settings::Settings;

/// Output schema version (`kind: "vibroacoustic"`).
pub const VERSION: u32 = 3;

/// Validate a `{design, structure}` (or design-with-structure) input:
/// every problem found plus the normalised structure settings.
pub fn check(v: &Value) -> (Vec<String>, Option<Value>) {
    let input = match io::parse(v) {
        Ok(i) => i,
        Err(e) => return (vec![e], None),
    };
    let s = match io::settings(&input) {
        Ok(s) => s,
        Err(e) => return (vec![e], None),
    };
    let structure = serde_json::to_value(&s).ok();
    let mut errs = cabinet::check_design(&input.raw, &input.design, &s);
    let shape_ok = errs.is_empty();
    errs.extend(s.validate());
    if shape_ok && errs.is_empty() {
        if let Err(e) = cabinet::build(&input.design, &s) {
            errs.push(e);
        }
    }
    (errs, structure)
}

/// Structural DOFs before supports are removed (the browser budget).
pub fn dof_estimate(s: &Settings) -> usize {
    let n = s.divisions as usize + 1;
    3 * (6 + s.shelves.len()) * n * n
}

pub fn materials_json() -> Value {
    json!(materials::MATERIALS)
}

/// A validated problem with its lumped sweep and the variants to solve.
pub struct Problem {
    /// The design JSON as given, with the sweep written into `sim`.
    pub raw: Value,
    pub design: EnclosureDesign,
    pub settings: Settings,
    pub lem: LemResponse,
    pub stages: Vec<(String, Settings)>,
}

impl Problem {
    pub fn new(v: &Value) -> Result<Problem, String> {
        let (errs, _) = check(v);
        if !errs.is_empty() {
            return Err(errs.join("; "));
        }
        let input = io::parse(v)?;
        let settings = io::settings(&input)?;
        let mut design = input.design;
        design.sim.f_lo = settings.f_min;
        design.sim.f_hi = settings.f_max;
        design.sim.n = settings.n_freqs as usize;
        let mut raw = input.raw;
        let sim = raw.as_object_mut().unwrap().entry("sim").or_insert_with(|| json!({}));
        if let Some(sim) = sim.as_object_mut() {
            sim.insert("f_lo".into(), json!(settings.f_min));
            sim.insert("f_hi".into(), json!(settings.f_max));
            sim.insert("n".into(), json!(settings.n_freqs));
            sim.entry("voltage").or_insert(json!(design.sim.voltage));
            sim.entry("distance").or_insert(json!(design.sim.distance));
        }
        let lem = horn_lem::solve(&design, Load::Lumped)?;
        let mut stages = vec![("braced".to_string(), settings.clone())];
        if settings.has_braces() && settings.compare_unbraced {
            stages.push(("unbraced".into(), settings.unbraced()));
        }
        Ok(Problem { raw, design, settings, lem, stages })
    }

    pub fn freqs(&self) -> &[f64] {
        &self.lem.freqs
    }

    /// Build a variant and compute its modes (the expensive step).
    pub fn prepare(&self, stage: usize) -> Result<Variant, String> {
        let (label, s) = &self.stages[stage];
        Variant::prepare(label, &self.design, s)
    }

    pub fn solve(&self, v: &mut Variant, until: usize) -> Result<(), String> {
        v.solve(&self.design, &self.lem, until)
    }

    pub fn variant_result(&self, v: &Variant) -> Value {
        v.finish(&self.design, &self.lem)
    }

    /// The analysis object: Python's `{kind, design, settings, variants, version}`.
    pub fn output(&self, variants: Vec<(String, Value)>) -> Value {
        let settings = serde_json::to_value(&self.settings).unwrap();
        let mut design = self.raw.clone();
        design.as_object_mut().unwrap().insert("structure".into(), settings.clone());
        json!({
            "kind": "vibroacoustic",
            "design": design,
            "settings": settings,
            "variants": variants.into_iter().collect::<serde_json::Map<_, _>>(),
            "version": VERSION,
        })
    }
}

/// Progress events of a full run.
pub enum Event<'a> {
    Status(String),
    Freq { stage: &'a str, done: usize, total: usize, freq: f64 },
}

/// Run every variant. `progress` returning `Err` cancels the run.
pub fn run(v: &Value, mut progress: impl FnMut(Event) -> Result<(), String>) -> Result<Value, String> {
    progress(Event::Status("Solving driver circuit…".into()))?;
    let problem = Problem::new(v)?;
    let total = problem.freqs().len();
    let mut results = Vec::new();
    for stage in 0..problem.stages.len() {
        let label = problem.stages[stage].0.clone();
        progress(Event::Status(format!("Assembling {label} panel modes…")))?;
        let mut variant = problem.prepare(stage)?;
        for i in 0..total {
            problem.solve(&mut variant, i + 1)?;
            progress(Event::Freq { stage: &label, done: i + 1, total, freq: problem.freqs()[i] })?;
        }
        #[allow(unused_mut)]
        let mut result = problem.variant_result(&variant);
        if problem.settings.radiation {
            #[cfg(feature = "radiation")]
            {
                progress(Event::Status(format!("Calculating {label} wall radiation…")))?;
                let stage_label = format!("{label} radiation");
                let spl = radiation_mesh::wall_spl(&variant.mesh, problem.freqs(), variant.nodal_velocities(), problem.design.sim.distance, |done, freq| {
                    progress(Event::Freq { stage: &stage_label, done, total, freq })
                })?;
                let o = result.as_object_mut().unwrap();
                o.insert("wall_spl_db".into(), json!(spl));
                o["warnings"].as_array_mut().unwrap().push(json!(
                    "Wall-only exterior SPL in free space; exterior fluid loading is not fed back into structural response. Radiation mesh needs a separate convergence check."
                ));
            }
            #[cfg(not(feature = "radiation"))]
            return Err("wall radiation requires the local horn-bem backend".into());
        }
        results.push((label, result));
    }
    Ok(problem.output(results))
}
