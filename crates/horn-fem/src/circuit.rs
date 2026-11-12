//! Lumped driver/box circuit coefficients for the structural model, from
//! the `horn-lem` sweep (port of `vibroacoustics.circuit_coefficients`).

use num_complex::Complex64;

use crate::cabinet::MotorSi;
use crate::cavity::Coefficients;
use horn_lem::LemResponse;

/// Coefficients of the single driver (slot 0; the cabinet model rejects
/// designs with more slots). Polarity and a filter enter through the
/// slot's sign, its source impedance `Ze + Zf + H·Rg` and the low-pass
/// transfer H on the drive voltage; without them this is the classic
/// `Bl·e/Ze` drive.
pub fn coefficients(lem: &LemResponse, index: usize, voltage: f64) -> Result<Coefficients, String> {
    let coupling = lem.coupling.as_ref().ok_or("lumped solve has no structural coupling data")?;
    let slot = coupling.drivers.first().ok_or("lumped solve has no driver coupling data")?;
    let f = lem.freqs[index];
    let w = 2.0 * std::f64::consts::PI * f;
    let jw = Complex64::new(0.0, w);
    let d = &slot.driver_si;
    let bx = &coupling.box_model;
    let ze = Complex64::new(slot.ze[index][0], slot.ze[index][1]);
    let drive = Complex64::new(slot.transfer[index][0], slot.transfer[index][1]) * voltage * slot.sign;
    let suspension = d.rms + 1.0 / (jw * d.cms);
    let zm = suspension + jw * slot.moving_mass_kg + d.bl * d.bl / ze;
    let free_flow = d.sd * d.bl * drive / (ze * zm);
    let mut yp = Complex64::new(0.0, 0.0);
    if let Some(port) = bx.port {
        let mut zp = port.rap + jw * port.map;
        if let Some(cap) = port.cap {
            zp += 1.0 / (jw * cap);
        }
        yp = 1.0 / zp;
    }
    let leak = bx.ral.map(|r| Complex64::new(1.0 / r, 0.0)).unwrap_or_default();
    Ok(Coefficients {
        zc: bx.rab + 1.0 / (jw * bx.cab),
        admittance: [d.sd * d.sd / zm, yp, leak],
        free_flow,
        f0: -d.bl * drive / ze,
        reaction: (d.bl * d.bl / ze + suspension) / d.sd,
    })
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
