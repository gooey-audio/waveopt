//! `export`: per finalist `design.json`, `cabinet.stl` and `summary.md`
//! (cut list, drivers, port, figures, scores), and the run's `summary.md`.

use std::collections::BTreeMap;
use std::fmt::Write as _;

use anyhow::Result;
use horn_geometry::enclosure::design::{BoxType, DriverFilter, PortShape};
use horn_geometry::enclosure::EnclosureDesign;
use serde_json::Value;

use super::{num, write_json, Ctx};

/// The JSON name of an enum value (`one_flanged`, `rear`, ...).
fn sname<T: serde::Serialize>(x: &T) -> String {
    serde_json::to_value(x).ok().and_then(|v| v.as_str().map(str::to_string)).unwrap_or_default()
}

fn f(v: &Value, d: usize) -> String {
    let x = num(v);
    if x.is_finite() {
        format!("{x:.d$}")
    } else {
        "–".into()
    }
}

/// (part, count, length, width, thickness) in mm for a butt-jointed box:
/// front and rear panels full size, sides between them, top and bottom
/// between the sides.
pub fn cut_list(d: &EnclosureDesign) -> Vec<(&'static str, u32, f64, f64, f64)> {
    let c = &d.cabinet;
    let (w, h, dp, t) = (c.width, c.height, c.depth, c.wall);
    vec![("baffle (front)", 1, h, w, t), ("rear panel", 1, h, w, t), ("side", 2, h, dp - 2.0 * t, t), ("top / bottom", 2, w - 2.0 * t, dp - 2.0 * t, t)]
}

/// (L in mH, C in µF) of a 2nd-order Butterworth low-pass (series L, shunt
/// C) into a resistive load Re: L = √2·Re/ω0, C = 1/(√2·Re·ω0).
pub fn lp2_values(re_ohm: f64, fc_hz: f64) -> (f64, f64) {
    let w0 = 2.0 * std::f64::consts::PI * fc_hz;
    (2f64.sqrt() * re_ohm / w0 * 1e3, 1.0 / (2f64.sqrt() * re_ohm * w0) * 1e6)
}

fn design_sheet(ctx: &Ctx, rank: usize, d: &EnclosureDesign, rec: &Value, fam: Option<&super::spec::Family>) -> String {
    let fam_name = fam.map_or("", |f| f.name.as_str());
    let mut s = String::new();
    let c = &d.cabinet;
    let b = &d.box_;
    let _ = writeln!(s, "# {rank}. {} — {fam_name}\n", rec["id"].as_str().unwrap_or("?"));
    if let Some(b) = fam.map(|f| f.blurb.as_str()).filter(|b| !b.is_empty()) {
        let _ = writeln!(s, "{b}\n");
    }
    let _ = writeln!(
        s,
        "Score **{}** ({}, {} scorer) · {} {} · {} {} · tier {}\n",
        f(&rec["score"], 1),
        rec["verdict"].as_str().unwrap_or("?"),
        ctx.scorer.as_str(),
        ctx.kmin,
        f(&rec["objectives"][&ctx.kmin], 2),
        ctx.kmax,
        f(&rec["objectives"][&ctx.kmax], 1),
        rec["tier"].as_str().unwrap_or("?")
    );
    let dv = &rec["derived"];
    let fg = &rec["figures"];
    let _ = writeln!(s, "## Figures\n");
    let _ = writeln!(s, "| | |\n|---|---|");
    let _ = writeln!(s, "| Net volume Vb | {:.1} L |", b.vb);
    if b.box_type == BoxType::Vented {
        let _ = writeln!(s, "| Tuning Fb | {} Hz |", f(&dv["fb"], 1));
    } else {
        let _ = writeln!(s, "| Fc / Qtc | {} Hz / {} |", f(&dv["fc"], 1), f(&dv["qtc"], 2));
    }
    let _ = writeln!(s, "| F3 (scored response) | {} Hz (target {} Hz) |", f(&fg["f3_hz"], 1), f(&fg["target_f3_hz"], 0));
    let _ = writeln!(s, "| F3 / F6 / F10 (lumped model) | {} / {} / {} Hz |", f(&dv["f3"], 1), f(&dv["f6"], 1), f(&dv["f10"], 1));
    let _ = writeln!(s, "| Target error | {} dB RMS |", f(&fg["target_error_db"], 2));
    let _ = writeln!(s, "| Baffle step | {} dB at {} Hz |", f(&rec["bem"]["baffle_step_db"], 1), f(&rec["bem"]["baffle_step_hz"], 0));
    let _ = writeln!(s, "| DI at 1 kHz | {} dB |", f(&rec["bem"]["di_1k_db"], 1));
    let _ = writeln!(s, "| Max SPL (passband) | {} dB |", f(&dv["max_spl_passband_db"], 1));
    let _ = writeln!(s, "| Peak excursion / port velocity | {} mm / {} m/s |", f(&dv["excursion_peak_mm"], 1), f(&dv["port_velocity_peak_ms"], 1));
    let _ = writeln!(s, "| Sensitivity | {} dB ({} V / {} m, {} space) |\n", f(&dv["sensitivity_db"], 1), d.sim.voltage, d.sim.distance, sname(&d.sim.space));

    let _ = writeln!(s, "## Cabinet\n");
    let _ = writeln!(s, "{:.0} W × {:.0} H × {:.0} D mm outside, {:.0} mm walls, {:.0} mm edge radius, fill {}.\n", c.width, c.height, c.depth, c.wall, c.edge_radius, sname(&b.fill));
    let _ = writeln!(s, "| Part | Count | Length | Width | Thickness |\n|---|---|---|---|---|");
    for (p, n, l, w, t) in cut_list(d) {
        let _ = writeln!(s, "| {p} | {n} | {l:.0} | {w:.0} | {t:.0} |");
    }
    let _ = writeln!(s, "\n## Drivers ({} wiring)\n", sname(&d.wiring));
    for (k, slot) in d.drivers.iter().enumerate() {
        let name = slot.driver.preset.clone().unwrap_or_else(|| "custom driver".into());
        let filt = match slot.filter {
            DriverFilter::None => "full range".to_string(),
            DriverFilter::Lowpass { fc, order } => {
                let mut x = format!("low-pass order {order} at {fc:.0} Hz");
                if order == 2 {
                    let (l, cap) = lp2_values(slot.driver.re, fc);
                    x.push_str(&format!(" (Butterworth into Re: L {l:.2} mH, C {cap:.0} µF)"));
                }
                x
            }
            DriverFilter::SeriesInductor { l_mh, r_ohm } => format!("series inductor {l_mh:.2} mH ({r_ohm:.2} Ω)"),
            DriverFilter::Active { hp, lp, gain_db, delay_ms } => {
                let sec = |what: &str, x: Option<horn_geometry::enclosure::FilterSection>| {
                    x.map(|x| {
                        let kind = match x.alignment {
                            horn_geometry::enclosure::Alignment::Butterworth => "Butterworth",
                            horn_geometry::enclosure::Alignment::LinkwitzRiley => "Linkwitz-Riley",
                        };
                        format!("{what} {kind} order {} at {:.0} Hz", x.order, x.fc)
                    })
                };
                let mut parts: Vec<String> = [sec("high-pass", hp), sec("low-pass", lp)].into_iter().flatten().collect();
                if gain_db != 0.0 {
                    parts.push(format!("gain {gain_db:+.1} dB"));
                }
                if delay_ms != 0.0 {
                    parts.push(format!("delay {delay_ms:.3} ms"));
                }
                format!("active (DSP): {}", if parts.is_empty() { "flat".to_string() } else { parts.join(", ") })
            }
        };
        let _ = writeln!(s, "{}. {name} at x {:.0}, y {:.0} mm from the baffle centre ({:.0} mm from the top), {} polarity, {filt}.", k + 1, slot.x, slot.y, 0.5 * c.height - slot.y, sname(&slot.polarity));
    }
    if b.box_type == BoxType::Vented {
        let p = &b.port;
        let shape = match p.shape {
            PortShape::Round { diameter } => format!("Ø{diameter:.0} mm round"),
            PortShape::Rect { width, height } => format!("{width:.0} × {height:.0} mm slot"),
        };
        let _ = writeln!(
            s,
            "\n## Port\n\n{} × {shape}, {:.0} mm long, {} ends, on the {} panel at x {:.0}, y {:.0} mm (centre of the row).",
            p.count,
            p.length.unwrap_or(f64::NAN),
            sname(&p.ends),
            sname(&p.position),
            c.port_x,
            c.port_y
        );
    }
    let _ = writeln!(s, "\n## Scores\n");
    for (name, v) in rec["scores"].as_object().into_iter().flatten() {
        let subs: Vec<String> = v["subscores"].as_object().into_iter().flatten().filter(|(_, x)| !x.is_null()).map(|(k, x)| format!("{k} {}", f(x, 2))).collect();
        let _ = writeln!(s, "- **{name}** {} ({}): {}", f(&v["score"], 1), v["verdict"].as_str().unwrap_or(""), subs.join(" · "));
    }
    let bad: Vec<&str> = rec["notes_bad"].as_array().into_iter().flatten().filter_map(|x| x.as_str()).collect();
    if !bad.is_empty() {
        let _ = writeln!(s, "\nNotes:");
        for n in bad {
            let _ = writeln!(s, "- {n}");
        }
    }
    let _ = writeln!(s, "\nFiles: `design.json` (load it in the studio or run `horn-cli box bem design.json`), `cabinet.stl`.");
    s
}

#[allow(clippy::too_many_arguments)]
pub(super) fn export(ctx: &Ctx, sample: &Value, screen: &Value, bem: &BTreeMap<String, Value>, local: &[Value], rescore: &BTreeMap<String, Value>, sel: &Value) -> Result<()> {
    let dir = ctx.path("export");
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir)?;
    let mut s = String::new();
    let sp = &ctx.spec;
    let _ = writeln!(s, "# {} · {}\n", sp.id, sp.title);
    if !sp.question.is_empty() {
        let _ = writeln!(s, "{}\n", sp.question);
    }
    let _ = writeln!(
        s,
        "Tiers: screen {} · rescore {} · scorer {} · objectives {} (min), {} (max){}\n",
        ctx.tier_label(&ctx.screen_tier),
        ctx.tier_label(&ctx.rescore_tier),
        ctx.scorer.as_str(),
        ctx.kmin,
        ctx.kmax,
        if ctx.dry { " · **dry run: lumped model with a piston load, no BEM**" } else { "" }
    );
    let _ = writeln!(s, "## Finalists\n");
    let _ = writeln!(s, "| # | Design | Family | {} | {} | Verdict | Vb L | W×H×D mm | Fb / Fc Hz | F3 Hz | Pareto |\n|---|---|---|---|---|---|---|---|---|---|---|", ctx.kmin, ctx.kmax);
    for c in sel["chosen"].as_array().into_iter().flatten() {
        let id = c["id"].as_str().unwrap_or("");
        let Some(rec) = rescore.get(id) else { continue };
        let Ok(d) = serde_json::from_value::<EnclosureDesign>(rec["design"].clone()) else { continue };
        let rank = c["rank"].as_u64().unwrap_or(0) as usize;
        let family = sp.family(rec["family"].as_str().unwrap_or("")).ok();
        let fam = family.map(|f| f.name.clone()).unwrap_or_default();
        let sub = dir.join(format!("{rank:02}-{id}"));
        std::fs::create_dir_all(&sub)?;
        let mut named = d.clone();
        named.name = format!("{} #{rank} {id}", sp.id);
        write_json(&sub.join("design.json"), &serde_json::to_value(&named)?)?;
        let prev = horn_mesh::cabinet_mesh::cabinet_preview(&d, 1.0);
        horn_mesh::write_stl_file(&prev.mesh.to_horn_mesh(), sub.join("cabinet.stl").to_str().unwrap_or("cabinet.stl")).map_err(|e| anyhow::anyhow!("{e}"))?;
        std::fs::write(sub.join("summary.md"), design_sheet(ctx, rank, &d, rec, family))?;
        let full = ctx.path(&format!("rescore/{id}.full.json"));
        if full.exists() {
            std::fs::copy(&full, sub.join("bem.json"))?;
        }
        let dv = &rec["derived"];
        let tune = if d.box_.box_type == BoxType::Vented { f(&dv["fb"], 1) } else { f(&dv["fc"], 1) };
        let _ = writeln!(
            s,
            "| {rank} | [{id}](export/{rank:02}-{id}/summary.md) | {fam} | {} | {} | {} | {:.1} | {:.0}×{:.0}×{:.0} | {tune} | {} | {} |",
            f(&rec["objectives"][&ctx.kmin], 2),
            f(&rec["objectives"][&ctx.kmax], 1),
            rec["verdict"].as_str().unwrap_or(""),
            d.box_.vb,
            d.cabinet.width,
            d.cabinet.height,
            d.cabinet.depth,
            f(&rec["figures"]["f3_hz"], 1),
            if c["pareto"] == Value::Bool(true) { "yes" } else { "" }
        );
    }

    let _ = writeln!(s, "\n## Stages\n");
    let _ = writeln!(s, "| Family | Drawn | Valid | Screened | BEM (sample) | Local steps | Rescored | Top rejections |\n|---|---|---|---|---|---|---|---|");
    for fam in &ctx.fams {
        let sf = &sample["families"][&fam.id];
        let screened = screen["records"].as_object().map_or(0, |m| m.values().filter(|r| r["family"] == Value::String(fam.id.clone())).count());
        let in_fam = |r: &&Value| r["family"] == Value::String(fam.id.clone());
        let bem_s = bem.values().filter(in_fam).filter(|r| r["origin"] == "sample").count();
        let bem_l = bem.values().filter(in_fam).filter(|r| r["origin"] != "sample").count();
        let res = rescore.values().filter(in_fam).count();
        let mut rej: Vec<(String, u64)> = sf["rejections_by_reason"].as_object().into_iter().flatten().map(|(k, v)| (k.clone(), v.as_u64().unwrap_or(0))).collect();
        rej.sort_by_key(|r| std::cmp::Reverse(r.1));
        let rej: Vec<String> = rej.iter().take(3).map(|(k, v)| format!("{k} {v}")).collect();
        let _ = writeln!(s, "| {} | {} | {} | {screened} | {bem_s} | {bem_l} | {res} | {} |", fam.id, sf["n_drawn"], sf["n_valid"], rej.join(", "));
    }
    if !local.is_empty() {
        let _ = writeln!(s, "\n## Local search\n");
        let _ = writeln!(s, "| Run | Start | Objective | Best | Objective | Solves | Rejected |\n|---|---|---|---|---|---|---|");
        for v in local {
            let _ = writeln!(
                s,
                "| {} | {} | {} | {} | {} | {} | {} |",
                v["run"].as_str().unwrap_or(""),
                v["start"].as_str().unwrap_or(""),
                f(&v["start_objective"], 4),
                v["best"].as_str().unwrap_or(""),
                f(&v["best_objective"], 4),
                v["solves"],
                v["rejected"]
            );
        }
    }
    let secs: f64 = bem.values().chain(rescore.values()).map(|r| num(&r["seconds"])).filter(|x| x.is_finite()).sum();
    let _ = writeln!(s, "\nBEM compute: {} over {} runs ({} threads per run).", super::fmt_s(secs), bem.len() + rescore.len(), rayon::current_num_threads());
    if !sp.build.assumptions.is_empty() {
        let _ = writeln!(s, "\n## Assumptions\n");
        for a in &sp.build.assumptions {
            let _ = writeln!(s, "- {a}");
        }
    }
    std::fs::write(ctx.path("summary.md"), s)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn lp2_is_butterworth() {
        let (l, c) = lp2_values(6.4, 300.0);
        // Q = Re·sqrt(C/L) = 1/√2.
        let q = 6.4 * ((c * 1e-6) / (l * 1e-3)).sqrt();
        assert!((q - 0.5f64.sqrt()).abs() < 1e-12);
        assert!((1.0 / (2.0 * std::f64::consts::PI * ((l * 1e-3) * (c * 1e-6)).sqrt()) - 300.0).abs() < 1e-9);
    }

    #[test]
    fn cut_list_volumes_add_up() {
        let d = horn_geometry::enclosure::presets::two_woofer_vented();
        let parts = cut_list(&d);
        let wood: f64 = parts.iter().map(|(_, n, l, w, t)| *n as f64 * l * w * t).sum();
        let c = &d.cabinet;
        let shell = c.width * c.height * c.depth - (c.width - 2.0 * c.wall) * (c.height - 2.0 * c.wall) * (c.depth - 2.0 * c.wall);
        assert!((wood - shell).abs() < 1e-6 * shell, "{wood} vs {shell}");
    }
}
