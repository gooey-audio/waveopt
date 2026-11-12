//! horn-wasm: browser bindings for the waveguide geometry (live preview,
//! instant checks, profile curves), the enclosure lumped model and the
//! ocarina model (pitch, tuner, calibration, meshes, print recipe). The
//! same Rust code generates the BEM and print meshes and solves the box on
//! the server, so what you see is what gets simulated.

use horn_geometry::enclosure::{drivers, presets as box_presets, EnclosureDesign};
use horn_geometry::waveguide::{checks, lens, lip::Lip, presets, shapes, HornSurface, WaveguideDesign};
use horn_mesh::waveguide_mesh::{bem_body, driver_dummy, print_body, MeshSizing, TaggedMesh};
use serde_json::json;
use wasm_bindgen::prelude::*;

fn parse(design_json: &str) -> Result<WaveguideDesign, JsValue> {
    serde_json::from_str(design_json).map_err(|e| JsValue::from_str(&format!("design JSON: {e}")))
}

/// Indexed triangle mesh handed to three.js.
#[wasm_bindgen]
pub struct MeshBuffers {
    positions: Vec<f32>,
    indices: Vec<u32>,
    tags: Vec<u8>,
    info: String,
}

#[wasm_bindgen]
impl MeshBuffers {
    #[wasm_bindgen(getter)]
    pub fn positions(&self) -> Vec<f32> {
        self.positions.clone()
    }
    #[wasm_bindgen(getter)]
    pub fn indices(&self) -> Vec<u32> {
        self.indices.clone()
    }
    /// Per-triangle physical tag (1 horn, 2 source, 3 enclosure, 4 front,
    /// 5 outer, 6 cone, 7 port, 31 lens).
    #[wasm_bindgen(getter)]
    pub fn tags(&self) -> Vec<u8> {
        self.tags.clone()
    }
    /// JSON with report/summary data for this mesh.
    #[wasm_bindgen(getter)]
    pub fn info(&self) -> String {
        self.info.clone()
    }
}

fn buffers(m: &TaggedMesh, info: serde_json::Value) -> MeshBuffers {
    MeshBuffers {
        positions: m.vertices.iter().flat_map(|v| [v[0] as f32, v[1] as f32, v[2] as f32]).collect(),
        indices: m.triangles.iter().flat_map(|t| *t).collect(),
        tags: m.tags.iter().map(|&t| t as u8).collect(),
        info: info.to_string(),
    }
}

/// All built-in presets (JSON array).
#[wasm_bindgen]
pub fn presets_json() -> String {
    serde_json::to_string(&presets::all()).unwrap_or_else(|_| "[]".into())
}

/// Printable part for the 3D view. `detail` scales element size (1 = fine, 2 = drag preview).
/// `tier` = "print" gives the fine print/mould-master mesh (ignores `detail`).
#[wasm_bindgen]
pub fn print_mesh(design_json: &str, detail: f64, tier: Option<String>) -> Result<MeshBuffers, JsValue> {
    let d = parse(design_json)?;
    if let Err(e) = d.validate() {
        return Err(JsValue::from_str(&e.join("; ")));
    }
    let sizing = match tier.as_deref() {
        None | Some("preview") => MeshSizing::preview().scaled(detail.clamp(0.5, 6.0)),
        Some("print") => MeshSizing::print(),
        Some(t) => return Err(JsValue::from_str(&format!("unknown tier {t}"))),
    };
    let p = print_body(&d, &sizing);
    Ok(buffers(&p.mesh, json!({ "report": p.report, "holes": p.holes, "cuts": p.cuts, "parts": p.parts, "brackets": p.brackets, "lens": p.lens })))
}

/// Compression-driver dummy (cylinder behind the rear plate) for the 3D view.
#[wasm_bindgen]
pub fn driver_mesh(design_json: &str) -> Result<MeshBuffers, JsValue> {
    let d = parse(design_json)?;
    Ok(buffers(&driver_dummy(&d), json!({})))
}

/// The BEM body that the solver sees (reduced by symmetry), with the
/// `bem_problem` fields (depth, throat/source radii, sizing) except the mesh.
#[wasm_bindgen]
pub fn bem_mesh(design_json: &str, tier: &str, scale: f64) -> Result<MeshBuffers, JsValue> {
    let d = parse(design_json)?;
    if let Err(e) = d.validate() {
        return Err(JsValue::from_str(&e.join("; ")));
    }
    let sizing = MeshSizing::by_name(tier).unwrap_or_else(MeshSizing::quick).refined(scale).map_err(|e| JsValue::from_str(&e))?;
    let m = bem_body(&d, &sizing);
    Ok(buffers(
        &m,
        json!({
            "summary": horn_mesh::waveguide_mesh::bem_summary(&m),
            "depth": d.depth,
            "throat_radius": d.throat_radius(),
            "source_radius": d.source_radius(),
            "sizing": sizing,
        }),
    ))
}

/// The BEM body with depth, throat/source radii and sizing (JSON, mm, f64
/// vertices): the same payload as `horn-cli wg bem`, for the browser solver.
#[wasm_bindgen]
pub fn bem_problem(design_json: &str, tier: &str, scale: f64) -> Result<String, JsValue> {
    let d = parse(design_json)?;
    if let Err(e) = d.validate() {
        return Err(JsValue::from_str(&format!("invalid design: {}", e.join("; "))));
    }
    let sizing = MeshSizing::by_name(tier)
        .ok_or_else(|| JsValue::from_str(&format!("unknown tier {tier}")))?
        .refined(scale)
        .map_err(|e| JsValue::from_str(&e))?;
    let m = bem_body(&d, &sizing);
    Ok(horn_mesh::waveguide_mesh::bem_payload(&d, &sizing, &m).to_string())
}

/// Instant checks (JSON).
#[wasm_bindgen]
pub fn check_json(design_json: &str) -> Result<String, JsValue> {
    let d = parse(design_json)?;
    serde_json::to_string(&checks::instant_report(&d)).map_err(|e| JsValue::from_str(&e.to_string()))
}

/// The design re-serialised with defaults for missing fields (JSON).
#[wasm_bindgen]
pub fn normalize_json(design_json: &str) -> Result<String, JsValue> {
    let d = parse(design_json)?;
    serde_json::to_string(&d).map_err(|e| JsValue::from_str(&e.to_string()))
}

/// Validation errors (JSON array of strings, empty when valid).
#[wasm_bindgen]
pub fn validate_json(design_json: &str) -> String {
    match parse(design_json) {
        Ok(d) => match d.validate() {
            Ok(()) => "[]".into(),
            Err(e) => serde_json::to_string(&e).unwrap_or_default(),
        },
        Err(e) => serde_json::to_string(&vec![e.as_string().unwrap_or_default()]).unwrap_or_default(),
    }
}

/// 2D curves for the profile editor: horizontal/vertical/diagonal
/// meridians (z, r) above and below the axis, the rim and faceplate outlines, and cross-sections.
#[wasm_bindgen]
pub fn profile_json(design_json: &str, n: usize) -> Result<String, JsValue> {
    let d = parse(design_json)?;
    let s = HornSurface::new(&d);
    let n = n.clamp(16, 400);
    let meridian = |theta: f64| -> Vec<[f64; 2]> {
        (0..=n)
            .map(|i| {
                let u = i as f64 / n as f64;
                let z = d.depth * (1.0 - (1.0 - u).powi(2));
                [z, s.radius(z, theta)]
            })
            .collect()
    };
    let pi = std::f64::consts::PI;
    let outline = |o: &shapes::Outline| -> Vec<[f64; 2]> { (0..=180).map(|i| o.point(i as f64 * 2.0 * pi / 180.0)).collect() };
    let section = |frac: f64| -> Vec<[f64; 2]> {
        let z = frac * d.depth;
        (0..=180)
            .map(|i| {
                let t = i as f64 * 2.0 * pi / 180.0;
                let r = s.radius(z, t);
                [r * t.cos(), r * t.sin()]
            })
            .collect()
    };
    let alpha: Vec<[f64; 2]> = (0..=180)
        .map(|i| {
            let t = i as f64 * 2.0 * pi / 180.0;
            [t.to_degrees(), 2.0 * s.alpha(t, 1.0).to_degrees()]
        })
        .collect();
    let sections: Vec<Vec<[f64; 2]>> = [0.25, 0.5, 0.75, 0.9].iter().map(|&f| section(f)).collect();
    // A rolled lip replaces the plate: its outer edge, and side sections
    // (z, r) of the arc for the meridian views.
    let lip = Lip::new(&d);
    let plate: Vec<[f64; 2]> = match &lip {
        Some(lip) => (0..=180)
            .map(|i| {
                let t = i as f64 * 2.0 * pi / 180.0;
                let r = lip.outer_radius(t);
                [r * t.cos(), r * t.sin()]
            })
            .collect(),
        None => outline(&shapes::plate_outline(&d)),
    };
    let lip_section = |theta: f64| -> Vec<[f64; 2]> { lip.as_ref().map_or_else(Vec::new, |lip| lip.section(theta, 24)) };
    Ok(json!({
        "h": meridian(0.0),
        "v": meridian(0.5 * pi),
        "d": meridian(0.25 * pi),
        "rim": outline(&shapes::rim_outline(&d)),
        "plate": plate,
        "lip_h": lip_section(0.0),
        "lip_v": lip_section(0.5 * pi),
        // Lower meridians: differ from the upper ones on a defined-coverage
        // (skewed, tapered or offset-mouth) horn.
        "v_down": meridian(-0.5 * pi),
        "d_down": meridian(-0.25 * pi),
        "lip_v_down": lip_section(-0.5 * pi),
        "rim_offset_y": d.rim.offset_y,
        "sections": sections,
        "coverage": alpha,
        "depth": d.depth,
        "throat_radius": d.throat_radius(),
        "lens": lens::profile(&d, n),
    })
    .to_string())
}

/// An enabled lens sized to cover this design's mouth (JSON `Lens`).
#[wasm_bindgen]
pub fn lens_defaults_json(design_json: &str) -> Result<String, JsValue> {
    let d = parse(design_json)?;
    serde_json::to_string(&lens::Lens::sized_for(&d)).map_err(|e| JsValue::from_str(&e.to_string()))
}

/// Derived lens geometry (index, focus, depths, gaps, plan and plate
/// sections), or `null` without a valid enabled lens.
#[wasm_bindgen]
pub fn lens_json(design_json: &str) -> Result<String, JsValue> {
    let d = parse(design_json)?;
    serde_json::to_string(&lens::profile(&d, 96)).map_err(|e| JsValue::from_str(&e.to_string()))
}

// ----------------------------------------------------------- enclosures

fn parse_box(design_json: &str) -> Result<EnclosureDesign, JsValue> {
    serde_json::from_str(design_json).map_err(|e| JsValue::from_str(&format!("enclosure JSON: {e}")))
}

/// Built-in enclosure presets (JSON array).
#[wasm_bindgen]
pub fn enclosure_presets_json() -> String {
    serde_json::to_string(&box_presets::all()).unwrap_or_else(|_| "[]".into())
}

/// Built-in drivers and passive radiators (JSON `{drivers, radiators}`).
#[wasm_bindgen]
pub fn driver_presets_json() -> String {
    json!({ "drivers": drivers::all(), "radiators": drivers::radiators() }).to_string()
}

/// Validation errors for an enclosure (JSON array of strings).
#[wasm_bindgen]
pub fn lem_validate_json(design_json: &str) -> String {
    match parse_box(design_json) {
        Ok(d) => match d.validate() {
            Ok(()) => "[]".into(),
            Err(e) => serde_json::to_string(&e).unwrap_or_default(),
        },
        Err(e) => serde_json::to_string(&vec![e.as_string().unwrap_or_default()]).unwrap_or_default(),
    }
}

/// Derive the dependent values of an enclosure (net volume from the
/// cabinet, port length from a target Fb, driver and ports kept on their
/// panels) and return the updated design JSON.
#[wasm_bindgen]
pub fn enclosure_sync_json(design_json: &str) -> Result<String, JsValue> {
    let mut d = parse_box(design_json)?;
    d.sync();
    serde_json::to_string(&d).map_err(|e| JsValue::from_str(&e.to_string()))
}

/// Helmholtz tuning of a vented box (Hz), or NaN for other box types.
#[wasm_bindgen]
pub fn vented_fb(design_json: &str) -> Result<f64, JsValue> {
    Ok(parse_box(design_json)?.vented_fb().unwrap_or(f64::NAN))
}

/// Port length (mm) that tunes a vented box to `fb`, allowing for the
/// port's own displacement of the net volume.
#[wasm_bindgen]
pub fn port_length_for_fb(design_json: &str, fb: f64) -> Result<f64, JsValue> {
    parse_box(design_json)?.port_length_for_fb(fb).map_err(|e| JsValue::from_str(&e))
}

/// Lumped-element solve (JSON `LemResponse`).
#[wasm_bindgen]
pub fn lem_solve(design_json: &str) -> Result<String, JsValue> {
    let d = parse_box(design_json)?;
    let r = horn_lem::solve(&d, horn_lem::Load::Lumped).map_err(|e| JsValue::from_str(&e))?;
    serde_json::to_string(&r).map_err(|e| JsValue::from_str(&e.to_string()))
}

/// Solve with a BEM radiation load (JSON `RadiationTable`): adds the
/// on-axis BEM SPL and baffle step to the response.
#[wasm_bindgen]
pub fn lem_solve_with_load(design_json: &str, load_json: &str) -> Result<String, JsValue> {
    let d = parse_box(design_json)?;
    let t: horn_lem::RadiationTable = serde_json::from_str(load_json).map_err(|e| JsValue::from_str(&format!("radiation load JSON: {e}")))?;
    let r = horn_lem::solve(&d, horn_lem::Load::Tabulated(t)).map_err(|e| JsValue::from_str(&e))?;
    serde_json::to_string(&r).map_err(|e| JsValue::from_str(&e.to_string()))
}

/// Cabinet preview: rounded box plus cone (tag 6) and port (tag 7) disks,
/// with the inner walls and port tubes inside for section views.
#[wasm_bindgen]
pub fn cabinet_preview(design_json: &str, detail: f64) -> Result<MeshBuffers, JsValue> {
    let d = parse_box(design_json)?;
    if let Err(e) = d.validate() {
        return Err(JsValue::from_str(&e.join("; ")));
    }
    let p = horn_mesh::cabinet_mesh::cabinet_preview(&d, detail);
    Ok(buffers(&p.mesh, json!({ "radiators": p.radiators })))
}

// ------------------------------------------------------------- ocarinas

use horn_geometry::ocarina::{checks as oc_checks, OcarinaDesign};
use horn_mesh::ocarina_mesh::{self, OcarinaSizing};

fn parse_oc(design_json: &str) -> Result<OcarinaDesign, JsValue> {
    serde_json::from_str(design_json).map_err(|e| JsValue::from_str(&format!("ocarina JSON: {e}")))
}

fn valid_oc(design_json: &str) -> Result<OcarinaDesign, JsValue> {
    let d = parse_oc(design_json)?;
    d.validate().map_err(|e| JsValue::from_str(&e.join("; ")))?;
    Ok(d)
}

fn to_js<T: serde::Serialize>(v: &T) -> Result<String, JsValue> {
    serde_json::to_string(v).map_err(|e| JsValue::from_str(&e.to_string()))
}

/// Built-in ocarinas, each tuned to its chart (JSON array).
#[wasm_bindgen]
pub fn ocarina_presets_json() -> String {
    serde_json::to_string(&horn_ocarina::presets()).unwrap_or_else(|_| "[]".into())
}

/// The design re-serialised with defaults for missing fields (JSON).
#[wasm_bindgen]
pub fn ocarina_normalize_json(design_json: &str) -> Result<String, JsValue> {
    to_js(&parse_oc(design_json)?)
}

/// Validation errors (JSON array of strings, empty when valid).
#[wasm_bindgen]
pub fn ocarina_validate_json(design_json: &str) -> String {
    match parse_oc(design_json) {
        Ok(d) => match d.validate() {
            Ok(()) => "[]".into(),
            Err(e) => serde_json::to_string(&e).unwrap_or_default(),
        },
        Err(e) => serde_json::to_string(&vec![e.as_string().unwrap_or_default()]).unwrap_or_default(),
    }
}

/// Re-place `n` holes (`thumbs` of them on the back), keeping diameters.
#[wasm_bindgen]
pub fn ocarina_layout_json(design_json: &str, n: usize, thumbs: usize) -> Result<String, JsValue> {
    let mut d = parse_oc(design_json)?;
    d.layout_holes(n.min(16), thumbs);
    to_js(&d)
}

/// Body for the 3D view (all holes open, mouthpiece as tag 3, holes 10+i,
/// window 4); `info` has the printability checks and derived sizes.
#[wasm_bindgen]
pub fn ocarina_preview(design_json: &str, detail: f64) -> Result<MeshBuffers, JsValue> {
    let d = valid_oc(design_json)?;
    let g = d.geometry();
    let m = ocarina_mesh::preview(&d, detail);
    Ok(buffers(&m, json!({ "checks": oc_checks::report(&d, &g), "volume_cm3": g.volume / 1000.0, "size": g.size, "f_mode1": g.f_mode1 })))
}

/// 2D drawing data for the outline editor (mm, scaled body frame).
#[wasm_bindgen]
pub fn ocarina_sketch_json(design_json: &str) -> Result<String, JsValue> {
    let d = valid_oc(design_json)?;
    let g = d.geometry();
    Ok(json!({
        "outer": g.outer,
        "inner": g.inner,
        "corners": d.corners(),
        "scale": d.body.scale,
        "holes": g.holes,
        "fingers": d.holes.iter().map(|h| h.finger.clone()).collect::<Vec<_>>(),
        "voicing": g.voicing,
        "size": g.size,
    })
    .to_string())
}

/// Predicted pitch per fingering plus printability checks (JSON).
#[wasm_bindgen]
pub fn ocarina_predict(design_json: &str) -> Result<String, JsValue> {
    let d = valid_oc(design_json)?;
    let g = d.geometry();
    Ok(json!({ "prediction": horn_ocarina::predict(&d), "checks": oc_checks::report(&d, &g) }).to_string())
}

/// Auto-tune: `{ design, report }` (JSON).
#[wasm_bindgen]
pub fn ocarina_tune(design_json: &str) -> Result<String, JsValue> {
    let d = valid_oc(design_json)?;
    let (design, report) = horn_ocarina::tune(&d).map_err(|e| JsValue::from_str(&e))?;
    Ok(json!({ "design": design, "report": report }).to_string())
}

/// Fit the model to `calibration.measurements` (`source = "played"`) or
/// `calibration.bem` (`"bem"`); returns the calibration with the updated design.
#[wasm_bindgen]
pub fn ocarina_calibrate(design_json: &str, source: &str) -> Result<String, JsValue> {
    let d = valid_oc(design_json)?;
    let src = match source {
        "bem" => horn_ocarina::Source::Bem,
        _ => horn_ocarina::Source::Played,
    };
    to_js(&horn_ocarina::calibrate(&d, src).map_err(|e| JsValue::from_str(&e))?)
}

/// Drill sizes to fix a print whose holes are `shift` mm off (JSON array).
#[wasm_bindgen]
pub fn ocarina_ream_advice(design_json: &str, shift: f64) -> Result<String, JsValue> {
    to_js(&horn_ocarina::ream_advice(&valid_oc(design_json)?, shift))
}

/// horn-bem problem for one fingering (`open_json`: hole indices) at a
/// tier ("quick" | "full"): `{ problem, open, drive_area_mm2, summary }`.
#[wasm_bindgen]
pub fn ocarina_bem_problem(design_json: &str, open_json: &str, tier: &str) -> Result<String, JsValue> {
    let d = valid_oc(design_json)?;
    let open: Vec<usize> = serde_json::from_str(open_json).map_err(|e| JsValue::from_str(&format!("open holes: {e}")))?;
    let sizing = OcarinaSizing::by_name(tier).ok_or_else(|| JsValue::from_str(&format!("unknown tier {tier}")))?;
    Ok(ocarina_mesh::bem_problem(&d, &open, sizing).to_string())
}

/// Resonance from `[{f, re, im}]` drive-patch impedance samples (JSON).
#[wasm_bindgen]
pub fn ocarina_fit_resonance(samples_json: &str) -> Result<String, JsValue> {
    let s: Vec<horn_ocarina::resonance::Sample> = serde_json::from_str(samples_json).map_err(|e| JsValue::from_str(&e.to_string()))?;
    to_js(&horn_ocarina::resonance::fit(&s))
}

/// Boolean recipe for the printable solid (JSON, see `ocarina_mesh::print_recipe`).
#[wasm_bindgen]
pub fn ocarina_print_recipe(design_json: &str) -> Result<String, JsValue> {
    Ok(ocarina_mesh::print_recipe(&valid_oc(design_json)?).to_string())
}
