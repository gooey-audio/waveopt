//! Lumped driver/box circuit coefficients for the structural model, from
//! the `horn-lem` sweep (port of `vibroacoustics.circuit_coefficients`).

use num_complex::Complex64;

use crate::cabinet::MotorSi;
use crate::cavity::Coefficients;
use horn_lem::LemResponse;

/// Coefficients of every driver slot at sweep index `index`, with `ports`
/// port openings sharing the port branch equally (see [`crate::cavity::columns`]).
///
/// Each slot uses its own source impedance `Ze + Zf + H·Rg`, its polarity
/// sign and the low-pass transfer H on the drive voltage: the classic
/// `Bl·e/Ze` drive without them. That is exact for a single slot, and for
/// several when they do not share a source (parallel wiring, `rg = 0`),
/// which the cabinet check asks of the coupled model.
pub fn coefficients(lem: &LemResponse, index: usize, voltage: f64, ports: usize) -> Result<Coefficients, String> {
    let coupling = lem.coupling.as_ref().ok_or("lumped solve has no structural coupling data")?;
    if coupling.drivers.is_empty() {
        return Err("lumped solve has no driver coupling data".into());
    }
    let f = lem.freqs[index];
    let w = 2.0 * std::f64::consts::PI * f;
    let jw = Complex64::new(0.0, w);
    let bx = &coupling.box_model;
    let (nd, pc, _) = crate::cavity::columns(coupling.drivers.len(), ports);
    let mut c = Coefficients { zc: bx.rab + 1.0 / (jw * bx.cab), admittance: Vec::with_capacity(nd + pc + 1), free_flow: vec![], f0: vec![], reaction: vec![] };
    for slot in &coupling.drivers {
        let d = &slot.driver_si;
        let ze = Complex64::new(slot.ze[index][0], slot.ze[index][1]);
        let drive = Complex64::new(slot.transfer[index][0], slot.transfer[index][1]) * voltage * slot.sign;
        let suspension = d.rms + 1.0 / (jw * d.cms);
        let zm = suspension + jw * slot.moving_mass_kg + d.bl * d.bl / ze;
        c.free_flow.push(d.sd * d.bl * drive / (ze * zm));
        c.admittance.push(d.sd * d.sd / zm);
        c.f0.push(-d.bl * drive / ze);
        c.reaction.push((d.bl * d.bl / ze + suspension) / d.sd);
    }
    let mut yp = Complex64::new(0.0, 0.0);
    if let Some(port) = bx.port {
        let mut zp = port.rap + jw * port.map;
        if let Some(cap) = port.cap {
            zp += 1.0 / (jw * cap);
        }
        yp = 1.0 / zp;
    }
    // Identical ports in parallel: each takes 1/pc of the branch admittance.
    for _ in 0..pc {
        c.admittance.push(yp / pc as f64);
    }
    c.admittance.push(bx.ral.map(|r| Complex64::new(1.0 / r, 0.0)).unwrap_or_default());
    Ok(c)
}

/// Basket reaction of slot `k` (N, outward along the baffle normal) from
/// the lumped network's own coil current and cone velocity:
/// `−s·Bl·i + (Rms + 1/(jωCms))·u`. For a single slot this equals
/// `f0 + reaction·Ud` of [`coefficients`]; with several it stays exact
/// when they share the source (series wiring, `rg`).
pub fn basket_force(lem: &LemResponse, index: usize, k: usize) -> Result<Complex64, String> {
    let coupling = lem.coupling.as_ref().ok_or("lumped solve has no structural coupling data")?;
    let slot = coupling.drivers.get(k).ok_or("lumped solve has no driver coupling data")?;
    let resp = lem.drivers.get(k).ok_or("lumped solve has no per-driver response")?;
    let d = &slot.driver_si;
    let w = 2.0 * std::f64::consts::PI * lem.freqs[index];
    let i = Complex64::new(slot.current[index][0], slot.current[index][1]);
    let u = Complex64::new(resp.ud[index][0], resp.ud[index][1]) / d.sd;
    let suspension = d.rms + 1.0 / (Complex64::new(0.0, w) * d.cms);
    Ok(-slot.sign * d.bl * i + suspension * u)
}

/// Free-air extra driver: cone velocity and the basket reaction force
/// (outward along the panel normal) at angular frequency `w`.
pub fn motor_response(m: &MotorSi, w: f64) -> (Complex64, Complex64) {
    let jw = Complex64::new(0.0, w);
    let ze = m.re + jw * m.le;
    let suspension = m.rms + 1.0 / (jw * m.cms);
    let zm = suspension + jw * m.mms + m.bl * m.bl / ze;
    let u = m.bl * m.voltage / ze / zm;
    let force = -m.bl * m.voltage / ze + (m.bl * m.bl / ze + suspension) * u;
    (u, force)
}
