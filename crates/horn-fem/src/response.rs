//! One cabinet variant: modes once, then a reduced complex solve per
//! frequency (port of `vibroacoustics.solve_variant`), accumulating the
//! scalar curves, per-panel energies and the nodal velocity field.

use num_complex::Complex64;
use serde_json::{json, Value};

use crate::assembly::Csr;
use crate::cabinet::{build, Model};
use crate::cavity::{cavity, coupled_response, Cavity};
use crate::circuit::{basket_force, coefficients, motor_response};
use crate::eigen::{lowest_modes, EigenInfo};
use crate::io::{db_to_u16, encode_u16, velocity_db, OFFSET_DB, SCALE_DB};
use crate::panel::{excitation_tag, Hole};
use crate::radiation_mesh::{wall_mesh, WallMesh};
use crate::settings::{Pressure, Settings, Wall};
use horn_geometry::enclosure::EnclosureDesign;
use horn_lem::{LemResponse, C, RHO};

const SQRT2: f64 = std::f64::consts::SQRT_2;

/// Per-frequency output of one variant.
#[derive(Default)]
struct Sweep {
    rms: Vec<f64>,
    maximum: Vec<f64>,
    accel: Vec<f64>,
    box_pressure: Vec<f64>,
    cone_flow: Vec<[f64; 2]>,
    /// Per driver, per frequency: basket reaction force (N, complex rms).
    basket_force: Vec<Vec<[f64; 2]>>,
    total_ke: Vec<f64>,
    radiated: Vec<f64>,
    /// Per panel, per frequency.
    panel_ke: Vec<Vec<f64>>,
    panel_vrms: Vec<Vec<f64>>,
    panel_rad: Vec<Vec<f64>>,
    /// Per frequency, nodal velocity (all nodes, RMS m/s).
    field: Vec<Vec<Complex64>>,
}

pub struct Variant {
    pub label: String,
    pub settings: Settings,
    pub model: Model,
    pub mode_frequencies: Vec<f64>,
    pub eigen: EigenInfo,
    /// Full modes, column-major `ndof × modes`.
    phi: Vec<f64>,
    modes: usize,
    eigenvalues: Vec<f64>,
    modal_loss: Vec<f64>,
    cav: Cavity,
    /// Projected cavity coupling, `n_ac × modes`.
    b: Vec<Vec<f64>>,
    /// Projected basket mounting weights of each driver slot.
    mounts: Vec<Vec<f64>>,
    ex_mount: Vec<Vec<f64>>,
    /// Per-panel modal mass matrices (modes × modes, row-major).
    panel_mass: Vec<Vec<f64>>,
    nodal_area: Vec<f64>,
    free_dofs: usize,
    sweep: Sweep,
    done: usize,
    pub mesh: WallMesh,
}

fn project(phi: &[f64], ndof: usize, modes: usize, v: &[f64]) -> Vec<f64> {
    (0..modes).map(|r| phi[r * ndof..(r + 1) * ndof].iter().zip(v).map(|(a, b)| a * b).sum()).collect()
}

impl Variant {
    pub fn prepare(label: &str, design: &EnclosureDesign, settings: &Settings) -> Result<Variant, String> {
        let model = build(design, settings)?;
        let asm = &model.asm;
        let (free, map) = asm.free_map();
        let nf = free.len();
        let k = Csr::from_triplets(&asm.k, nf, &map, |_| true);
        let m = Csr::from_triplets(&asm.m, nf, &map, |_| true);
        let modes_out = lowest_modes(&k, &m, settings.modes as usize)?;
        let modes = modes_out.values.len();
        let ndof = asm.ndof;
        let mut phi = vec![0.0; ndof * modes];
        for r in 0..modes {
            for (i, &d) in free.iter().enumerate() {
                phi[r * ndof + d] = modes_out.vectors[r * nf + i];
            }
        }
        let eigenvalues = modes_out.values.clone();
        let mode_frequencies: Vec<f64> = eigenvalues.iter().map(|l| l.sqrt() / (2.0 * std::f64::consts::PI)).collect();
        // Modal loss: strain-energy weighted group loss factors,
        // η_r = Σ_g η_g φᵀK_gφ / φᵀKφ (exactly η for one material).
        let uniform = asm.group_loss.iter().all(|g| g.1 == asm.group_loss[0].1);
        let modal_loss: Vec<f64> = if uniform {
            vec![asm.group_loss[0].1; modes]
        } else {
            let slot: std::collections::HashMap<usize, usize> = asm.group_loss.iter().enumerate().map(|(i, g)| (g.0, i)).collect();
            let ng = asm.group_loss.len();
            let mut energy = vec![0.0; modes * ng];
            for t in 0..asm.k.len() {
                let (r, c, v) = (asm.k.rows[t], asm.k.cols[t], asm.k.vals[t]);
                let gi = slot[&asm.k.groups[t]];
                for q in 0..modes {
                    energy[q * ng + gi] += v * phi[q * ndof + r] * phi[q * ndof + c];
                }
            }
            (0..modes)
                .map(|q| {
                    let e = &energy[q * ng..(q + 1) * ng];
                    e.iter().zip(&asm.group_loss).map(|(v, g)| v * g.1).sum::<f64>() / e.iter().sum::<f64>()
                })
                .collect()
        };
        let order = if settings.pressure == Pressure::Coupled { settings.cavity_order as usize } else { 0 };
        let extra: Vec<(usize, Hole)> = model
            .excitations
            .iter()
            .enumerate()
            .filter(|(_, e)| e.cavity_source)
            .map(|(i, e)| (e.panel, *asm.panels[e.panel].holes.iter().find(|h| h.tag == excitation_tag(i)).unwrap()))
            .collect();
        let cav = cavity(asm, model.geom.inner_min, model.geom.dims, order, model.drivers, model.ports, &extra);
        let b: Vec<Vec<f64>> = cav.coupling.iter().map(|row| project(&phi, ndof, modes, row)).collect();
        let mounts = asm.mounts.iter().map(|v| project(&phi, ndof, modes, v)).collect();
        let ex_mount = asm.ex_mount.iter().map(|v| project(&phi, ndof, modes, v)).collect();
        // Per-panel modal mass Φᵀ M_p Φ from the panel's own mass entries.
        let mut panel_mass = Vec::with_capacity(asm.panels.len());
        for (pi, panel) in asm.panels.iter().enumerate() {
            let (lo, hi) = (panel.offset, panel.offset + 3 * panel.nodes());
            let mut y = vec![0.0; (hi - lo) * modes];
            for t in 0..asm.m.len() {
                if asm.m.groups[t] != pi {
                    continue;
                }
                let (r, c, v) = (asm.m.rows[t], asm.m.cols[t], asm.m.vals[t]);
                for q in 0..modes {
                    y[q * (hi - lo) + r - lo] += v * phi[q * ndof + c];
                }
            }
            let mut mp = vec![0.0; modes * modes];
            for a in 0..modes {
                let pa = &phi[a * ndof + lo..a * ndof + hi];
                for c in a..modes {
                    let s: f64 = pa.iter().zip(&y[c * (hi - lo)..(c + 1) * (hi - lo)]).map(|(x, z)| x * z).sum();
                    mp[a * modes + c] = s;
                    mp[c * modes + a] = s;
                }
            }
            panel_mass.push(mp);
        }
        let nodal_area: Vec<f64> = asm.panels.iter().flat_map(|p| p.nodal_area()).collect();
        let mesh = wall_mesh(asm, &model.geom);
        Ok(Variant {
            label: label.into(),
            settings: settings.clone(),
            mode_frequencies,
            eigen: modes_out.info,
            phi,
            modes,
            eigenvalues,
            modal_loss,
            cav,
            b,
            mounts,
            ex_mount,
            panel_mass,
            nodal_area,
            free_dofs: nf,
            sweep: Sweep { basket_force: vec![vec![]; model.drivers], panel_ke: vec![vec![]; model.asm.panels.len()], panel_vrms: vec![vec![]; model.asm.panels.len()], panel_rad: vec![vec![]; model.asm.panels.len()], ..Default::default() },
            done: 0,
            mesh,
            model,
        })
    }

    pub fn done(&self) -> usize {
        self.done
    }

    /// Solve frequencies `done..until` of the sweep.
    pub fn solve(&mut self, design: &EnclosureDesign, lem: &LemResponse, until: usize) -> Result<(), String> {
        let until = until.min(lem.freqs.len());
        while self.done < until {
            self.solve_one(design, lem, self.done)?;
            self.done += 1;
        }
        Ok(())
    }

    fn solve_one(&mut self, design: &EnclosureDesign, lem: &LemResponse, i: usize) -> Result<(), String> {
        let s = &self.settings;
        let asm = &self.model.asm;
        let nm = self.modes;
        let ndof = asm.ndof;
        let freq = lem.freqs[i];
        let w = 2.0 * std::f64::consts::PI * freq;
        let diag: Vec<Complex64> = (0..nm).map(|r| Complex64::new(self.eigenvalues[r], self.eigenvalues[r] * self.modal_loss[r]) - w * w).collect();
        let coef = coefficients(lem, i, design.sim.voltage, self.model.ports)?;
        let nd = coef.drivers();
        // Extra excitations: modal force and prescribed cavity volume velocity.
        let mut f_extra = vec![Complex64::new(0.0, 0.0); nm];
        let mut q_extra = Vec::new();
        for (e, ex) in self.model.excitations.iter().enumerate() {
            let (u, force) = match ex.motor {
                Some(m) => motor_response(&m, w),
                None => (Complex64::new(0.0, 0.0), ex.force),
            };
            for r in 0..nm {
                f_extra[r] += self.ex_mount[e][r] * force;
            }
            if ex.cavity_source {
                q_extra.push(ex.sd * u);
            }
        }
        let mut forces = Vec::with_capacity(nd);
        let (q, p0, flow0) = if s.pressure == Pressure::Coupled {
            let (q, p, flow) = coupled_response(w, &diag, &self.b, &self.mounts, &self.cav.omega, &self.cav.sources, &coef, s.cavity_loss_factor, lem.coupling.as_ref().unwrap().box_model.vb_eff, &f_extra, &q_extra);
            for (k, f) in flow[..nd].iter().enumerate() {
                forces.push(coef.f0[k] + coef.reaction[k] * f);
            }
            let mut ud = flow[0];
            for f in &flow[1..nd] {
                ud += f;
            }
            (q, p[0], ud)
        } else {
            let mut pb = Complex64::new(lem.box_pressure_pa[i][0], lem.box_pressure_pa[i][1]);
            let mut ud = Complex64::new(lem.ud[i][0], lem.ud[i][1]);
            if nd == 1 {
                // Extra cavity sources shift the uniform pressure through the
                // lumped node (a single slot; the cabinet check rejects them
                // with several).
                let qe: Complex64 = q_extra.iter().sum();
                if qe != Complex64::new(0.0, 0.0) {
                    let ysum: Complex64 = coef.admittance.iter().sum();
                    let dp = -coef.zc * qe / (1.0 + coef.zc * ysum);
                    pb += dp;
                    ud += coef.admittance[0] * dp;
                }
                forces.push(coef.f0[0] + coef.reaction[0] * ud);
            } else {
                // Every basket from its slot's own current and cone velocity.
                for k in 0..nd {
                    forces.push(basket_force(lem, i, k)?);
                }
            }
            let q: Vec<Complex64> = (0..nm)
                .map(|r| {
                    let mut f = self.b[0][r] * pb;
                    for (k, force) in forces.iter().enumerate() {
                        f += self.mounts[k][r] * *force;
                    }
                    (f + f_extra[r]) / diag[r]
                })
                .collect();
            (q, pb, ud)
        };
        for (k, f) in forces.iter().enumerate() {
            self.sweep.basket_force[k].push([f.re, f.im]);
        }
        // Nodal w velocity of every node.
        let nodes = ndof / 3;
        let jw = Complex64::new(0.0, w);
        let mut vel = vec![Complex64::new(0.0, 0.0); nodes];
        for r in 0..nm {
            let col = &self.phi[r * ndof..(r + 1) * ndof];
            let qr = q[r];
            for (node, v) in vel.iter_mut().enumerate() {
                let p = col[3 * node];
                if p != 0.0 {
                    *v += qr * p;
                }
            }
        }
        for v in vel.iter_mut() {
            *v *= jw;
        }
        // Wall scalars (Python: area-weighted over walls, peaks over walls).
        let wall_nodes = asm.panels[asm.walls - 1].offset / 3 + asm.panels[asm.walls - 1].nodes();
        let (mut num, mut den, mut vmax) = (0.0, 0.0, 0.0f64);
        for node in 0..wall_nodes {
            let a = self.nodal_area[node];
            num += a * vel[node].norm_sqr();
            den += a;
            vmax = vmax.max(vel[node].norm());
        }
        self.sweep.rms.push((num / den).sqrt() * 1000.0);
        self.sweep.maximum.push(vmax / w * SQRT2 * 1000.0);
        self.sweep.accel.push(vmax * w * SQRT2);
        self.sweep.box_pressure.push(p0.norm());
        self.sweep.cone_flow.push([flow0.re, flow0.im]);
        self.sweep.radiated.push(RHO * C * num);
        self.sweep.total_ke.push(0.5 * w * w * q.iter().map(|x| x.norm_sqr()).sum::<f64>());
        for (pi, panel) in asm.panels.iter().enumerate() {
            let mp = &self.panel_mass[pi];
            let mut ke = Complex64::new(0.0, 0.0);
            for a in 0..nm {
                let mut row = Complex64::new(0.0, 0.0);
                for c in 0..nm {
                    row += mp[a * nm + c] * q[c];
                }
                ke += q[a].conj() * row;
            }
            self.sweep.panel_ke[pi].push(0.5 * w * w * ke.re);
            let base = panel.offset / 3;
            let (mut pn, mut pd) = (0.0, 0.0);
            for k in 0..panel.nodes() {
                let a = self.nodal_area[base + k];
                pn += a * vel[base + k].norm_sqr();
                pd += a;
            }
            self.sweep.panel_vrms[pi].push(if pd > 0.0 { (pn / pd).sqrt() * 1000.0 } else { 0.0 });
            self.sweep.panel_rad[pi].push(if pi < asm.walls { RHO * C * pn } else { 0.0 });
        }
        self.sweep.field.push(vel);
        Ok(())
    }

    /// Per-frequency nodal velocities (for wall radiation).
    pub fn nodal_velocities(&self) -> &[Vec<Complex64>] {
        &self.sweep.field
    }

    /// The variant's result object (Python `solve_variant` keys plus v2 additions).
    pub fn finish(&self, design: &EnclosureDesign, lem: &LemResponse) -> Value {
        let s = &self.settings;
        let asm = &self.model.asm;
        let g = &self.model.geom;
        let freqs = &lem.freqs;
        let nm = self.modes;
        let ndof = asm.ndof;
        let nodes = ndof / 3;
        let mut notes: Vec<String> = vec![
            "Panel-bending FEM with supported edges; excludes whole-cabinet rocking, in-plane motion and flexible corner translation.".into(),
        ];
        let ortho = s.material.orthotropic.is_some() || Wall::ALL.iter().any(|w| s.panels.get(*w).and_then(|p| p.material.as_ref()).map(|m| m.orthotropic.is_some()).unwrap_or(false));
        notes.push(if ortho {
            "Orthotropic panels use a homogenised plate (E1, E2, G12 with 0° or 90° face grain); lamination and measured joint/damping properties need a more detailed model.".into()
        } else {
            "Isotropic material; plywood grain/lamination and measured joint/damping properties need a more detailed model.".into()
        });
        notes.push("Openings use a stepped mesh. Braces are axial bars with compliant end joints; brace bending, port ducts and internal partitions are not meshed.".into());
        notes.push("Driver opening uses the effective piston area, which may differ from the actual baffle cutout. Mass and load are distributed over its perimeter.".into());
        notes.push("Driver basket loading includes motor and suspension reactions; driver motion is relative to a fixed basket approximation.".into());
        notes.push("Net box volume is used as entered; subtract brace/driver/port displacement yourself. Comparing braces holds net volume fixed.".into());
        let max_dim = g.dims.iter().cloned().fold(0.0, f64::max);
        if s.pressure == Pressure::Uniform {
            notes.push(format!(
                "Uniform pressure is a low-frequency approximation; the first rectangular cavity mode is {:.0} Hz. Wall motion does not reload the circuit in this mode.",
                C / (2.0 * max_dim)
            ));
        } else {
            notes.push("Coupled rectangular cavity modes reload the driver and port and include wall feedback. Filling uses effective volume; brace scattering and distributed absorption are omitted.".into());
        }
        if let Some(&last) = self.mode_frequencies.last() {
            if last < 1.5 * s.f_max {
                notes.push(format!("Highest retained structural mode is {last:.0} Hz; increase mode count and compare convergence for this sweep."));
            }
        }
        if self.eigen.converged < self.eigen.requested {
            notes.push(format!("Only {} of {} requested structural modes converged; the modal sum is truncated there.", self.eigen.converged, self.eigen.requested));
        }
        if design.cabinet.edge_radius != 0.0 {
            notes.push("Rounded cabinet edges are approximated as square edges in this analysis.".into());
        }
        let geom_volume = g.volume() * 1000.0;
        if (geom_volume - design.box_.vb).abs() / geom_volume > 0.1 {
            notes.push(format!(
                "Geometric air volume is {geom_volume:.2} L, versus {:.2} L entered. Cavity wavelengths use geometry; compliance uses entered effective volume.",
                design.box_.vb
            ));
        }
        if let Some(gross) = design.gross_volume_l() {
            if (gross - geom_volume).abs() > 0.005 * gross.max(1e-9) {
                notes.push(format!(
                    "Per-panel wall thicknesses give a {geom_volume:.2} L interior, {:+.2} L from the lumped model's {gross:.2} L (which uses cabinet.wall on every side).",
                    geom_volume - gross
                ));
            }
        }
        if self.model.drivers > 1 {
            notes.push(format!(
                "{} drivers: each opening carries its own basket mass (driver_mass_kg) and reaction{}.",
                self.model.drivers,
                if s.pressure == Pressure::Uniform { ", from that slot's current and cone velocity in the lumped network" } else { "; the coupled cavity reloads every cone" }
            ));
        }
        if self.model.ports > 1 {
            notes.push(format!("{} port openings share the lumped port branch equally.", self.model.ports));
        }
        if !s.excitations.is_empty() {
            notes.push("Extra excitations: force sources are prescribed; extra drivers are solved in free air (their box loading is not modelled) and load the panel through their motor and suspension reactions.".into());
        }
        if !s.shelves.is_empty() {
            notes.push("Shelf braces: bending plates with pinned edges, membrane ties between opposite walls (none across the window) and glue-line rotational coupling; they are acoustically transparent in the cavity model.".into());
        }

        // Normalised mode shapes (w only) of the first 12 modes.
        let shown = nm.min(12);
        let mut visual = vec![vec![0.0; nodes]; shown];
        for (r, vis) in visual.iter_mut().enumerate() {
            let col = &self.phi[r * ndof..(r + 1) * ndof];
            let big = (0..nodes).map(|k| col[3 * k].abs()).fold(0.0, f64::max).max(1e-30);
            for k in 0..nodes {
                vis[k] = col[3 * k] / big;
            }
        }
        // Third-octave bands that contain at least one sample.
        let mut centres = vec![];
        let mut edges = vec![];
        let mut members: Vec<Vec<usize>> = vec![];
        for k in -30..=20 {
            let fc = 1000.0 * 2f64.powf(k as f64 / 3.0);
            let (lo, hi) = (fc * 2f64.powf(-1.0 / 6.0), fc * 2f64.powf(1.0 / 6.0));
            let idx: Vec<usize> = (0..self.done).filter(|&i| freqs[i] >= lo && freqs[i] < hi).collect();
            if !idx.is_empty() {
                centres.push(fc);
                edges.push([lo, hi]);
                members.push(idx);
            }
        }
        let n_panels = asm.panels.len();
        let total_ke_at = |i: usize| (0..n_panels).map(|p| self.sweep.panel_ke[p][i]).sum::<f64>();
        let panel_view = |pi: usize| -> Value {
            let panel = &asm.panels[pi];
            let start = panel.offset / 3;
            let ke = &self.sweep.panel_ke[pi];
            let fraction: Vec<f64> = (0..self.done).map(|i| {
                let t = total_ke_at(i);
                if t > 0.0 { ke[i] / t } else { 0.0 }
            }).collect();
            let band: Vec<f64> = members
                .iter()
                .map(|idx| {
                    let t: f64 = idx.iter().map(|&i| total_ke_at(i)).sum();
                    if t > 0.0 { idx.iter().map(|&i| ke[i]).sum::<f64>() / t } else { 0.0 }
                })
                .collect();
            let (material, grain, thickness) = if pi < asm.walls {
                let wall = Wall::ALL[pi];
                let o = s.panels.get(wall);
                (o.and_then(|p| p.material.as_ref()).unwrap_or(&s.material).preset.clone(), o.map(|p| p.grain).unwrap_or(0), g.t[pi])
            } else {
                let sh = &s.shelves[pi - asm.walls];
                (sh.material.as_ref().unwrap_or(&s.material).preset.clone(), 0, sh.thickness_mm * 1e-3)
            };
            json!({
                "name": panel.name,
                "width_mm": panel.a * 1000.0,
                "height_mm": panel.b * 1000.0,
                "divisions": panel.n,
                "tags": panel.tags,
                // Exact opening outlines (the mesh resolves them per element).
                "holes": panel.holes.iter().map(|h| json!({
                    "cx_mm": h.cx * 1000.0, "cy_mm": h.cy * 1000.0, "rx_mm": h.rx * 1000.0, "ry_mm": h.ry * 1000.0,
                    "round": h.round, "tag": h.tag,
                })).collect::<Vec<_>>(),
                "mode_shapes": visual.iter().map(|v| &v[start..start + panel.nodes()]).collect::<Vec<_>>(),
                "node_offset": start,
                "thickness_mm": thickness * 1000.0,
                "material_preset": material,
                "grain": grain,
                "origin_mm": panel.origin.map(|x| x * 1000.0),
                "u": panel.u,
                "v": panel.v,
                "normal": panel.normal,
                "kinetic_energy_j": ke,
                "energy_fraction": fraction,
                "velocity_rms_mm_s": self.sweep.panel_vrms[pi],
                "radiated_power_proxy_w": self.sweep.panel_rad[pi],
                "band_energy_fraction": band,
            })
        };
        let panels: Vec<Value> = (0..asm.walls).map(panel_view).collect();
        let shelves: Vec<Value> = self
            .model
            .shelves
            .iter()
            .enumerate()
            .map(|(i, sm)| {
                let mut v = panel_view(sm.panel);
                let p = &asm.panels[sm.panel];
                let corners = [p.point(0.0, 0.0), p.point(p.a, 0.0), p.point(p.a, p.b), p.point(0.0, p.b)].map(|c| c.map(|x| x * 1000.0));
                let o = v.as_object_mut().unwrap();
                o.insert("axis".into(), json!(sm.axis));
                o.insert("position".into(), json!(s.shelves[i].position));
                o.insert("window".into(), json!(s.shelves[i].window));
                o.insert("corners_mm".into(), json!(corners));
                o.insert("mass_kg".into(), json!(sm.mass));
                o.insert("membrane_ties".into(), json!(sm.ties));
                v
            })
            .collect();
        let excitations: Vec<Value> = self
            .model
            .excitations
            .iter()
            .map(|e| json!({
                "kind": match e.kind { crate::settings::ExcitationKind::Force => "force", crate::settings::ExcitationKind::Motor => "motor" },
                "panel": e.wall.name(),
                "centre_mm": e.centre.map(|x| x * 1000.0),
                "local_mm": e.local.map(|x| x * 1000.0),
                "normal": e.normal,
                "radius_mm": e.radius * 1000.0,
                "mass_kg": e.mass,
                "sd_cm2": e.sd * 1e4,
                "cavity_source": e.cavity_source,
            }))
            .collect();
        let mut out = json!({
            "frequencies_hz": &freqs[..self.done],
            "mode_frequencies_hz": self.mode_frequencies,
            "panel_velocity_rms_mm_s": self.sweep.rms,
            "peak_displacement_mm": self.sweep.maximum,
            "peak_acceleration_m_s2": self.sweep.accel,
            "box_pressure_pa": self.sweep.box_pressure,
            "brace_mass_kg": asm.brace_mass,
            "brace_volume_l": asm.brace_volume * 1000.0,
            "geometric_volume_l": geom_volume,
            "panels": panels,
            "warnings": notes,
            "structural_dofs": self.free_dofs,
            "cavity_modes": self.cav.omega.len(),
            "cone_volume_velocity": self.sweep.cone_flow,
            "basket_force_n": self.sweep.basket_force,
            "interior_mm": {
                "width": g.dims[0] * 1000.0, "height": g.dims[1] * 1000.0, "depth": g.dims[2] * 1000.0,
                "origin_mm": g.inner_min.map(|x| x * 1000.0),
            },
            "thickness_mm": Wall::ALL.iter().map(|w| (w.name().to_string(), json!(g.t[w.index()] * 1000.0))).collect::<serde_json::Map<_, _>>(),
            "total_kinetic_energy_j": self.sweep.total_ke,
            "radiated_power_proxy_w": self.sweep.radiated,
            "excitations": excitations,
            "shelves": shelves,
            "modal_loss_factor": self.modal_loss,
            "solver": {
                "dofs": self.free_dofs,
                "eigen": self.eigen,
                "converged_modes": self.eigen.converged,
                "krylov": self.eigen.krylov,
            },
        });
        if s.field {
            let o = out.as_object_mut().unwrap();
            o.insert("field".into(), self.field(&members, &centres, &edges));
            o.insert("mesh".into(), json!(self.mesh));
        }
        out
    }

    fn field(&self, members: &[Vec<usize>], centres: &[f64], edges: &[[f64; 2]]) -> Value {
        let asm = &self.model.asm;
        let nodes = asm.ndof / 3;
        // Range over structural (solid) nodes only.
        let mut solid = vec![false; nodes];
        for p in &asm.panels {
            for (q, quad) in p.quads.iter().enumerate() {
                if p.active[q] {
                    for &k in quad {
                        solid[p.offset / 3 + k] = true;
                    }
                }
            }
        }
        let (mut lo, mut hi) = (f64::INFINITY, f64::NEG_INFINITY);
        let mut values = Vec::with_capacity(self.done * nodes);
        for f in &self.sweep.field {
            for (k, v) in f.iter().enumerate() {
                let db = velocity_db(v.norm());
                // Supported edges do not move; keep them out of the range.
                if solid[k] && v.norm() > 0.0 {
                    lo = lo.min(db);
                    hi = hi.max(db);
                }
                values.push(db_to_u16(if solid[k] { db } else { OFFSET_DB }));
            }
        }
        let mut bands = Vec::with_capacity(members.len() * nodes);
        for idx in members {
            for k in 0..nodes {
                let mean: f64 = idx.iter().map(|&i| self.sweep.field[i][k].norm_sqr()).sum::<f64>() / idx.len() as f64;
                bands.push(db_to_u16(if solid[k] { velocity_db(mean.sqrt()) } else { OFFSET_DB }));
            }
        }
        json!({
            "encoding": "u16le",
            "unit": "dB re 1 µm/s",
            "scale_db": SCALE_DB,
            "offset_db": OFFSET_DB,
            "nodes": nodes,
            "n_freqs": self.done,
            "v_db": encode_u16(&values),
            "min_db": if lo.is_finite() { lo } else { OFFSET_DB },
            "max_db": if hi.is_finite() { hi } else { OFFSET_DB },
            "bands": { "centres_hz": centres, "edges_hz": edges, "v_db": encode_u16(&bands) },
        })
    }
}
