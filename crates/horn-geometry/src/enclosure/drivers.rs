//! Built-in drivers, transcribed from manufacturer datasheets (small-signal
//! Thiele/Small set; Bl/Mms/Cms follow from it). `source` names the sheet.

use serde::{Deserialize, Serialize};

use super::design::{Driver, PassiveRadiator};

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct DriverPreset {
    pub name: String,
    pub source: String,
    /// Published sensitivity (dB, 2.83 V / 1 m) for comparison.
    pub sensitivity_db: f64,
    pub driver: Driver,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct RadiatorPreset {
    pub name: String,
    pub source: String,
    pub pr: PassiveRadiator,
}

#[allow(clippy::too_many_arguments)]
fn ts(name: &str, source: &str, re: f64, le: f64, fs: f64, qms: f64, qes: f64, vas: f64, sd: f64, xmax: f64, pe: f64, spl: f64) -> DriverPreset {
    DriverPreset {
        name: name.into(),
        source: source.into(),
        sensitivity_db: spl,
        driver: Driver {
            preset: Some(name.into()),
            re,
            le,
            semi_inductance: None,
            use_lumped: false,
            fs: Some(fs),
            qms: Some(qms),
            qes: Some(qes),
            vas: Some(vas),
            bl: None,
            mms: None,
            mmd: None,
            cms: None,
            rms: None,
            sd,
            xmax,
            pe,
        },
    }
}

/// Vas (L) from a sensitivity at 2.83 V / 1 m (half space, power into Re),
/// for tweeter sheets that omit Vas. η0 comes from
/// `SPL = 10·log10(η0·ρc/(2π·p_ref²)) + 10·log10(2.83²/Re)`, then
/// `Vas = η0·c³·Qes / (4π²·Fs³)`. The constants are horn-lem's (ρ 1.21 kg/m³,
/// c 343 m/s), so the lumped model reproduces the sensitivity. Only the
/// passband level depends on it for a sealed tweeter.
pub fn vas_from_sensitivity(spl_2v83: f64, re: f64, fs: f64, qes: f64) -> f64 {
    const RHO: f64 = 1.21;
    const C: f64 = 343.0;
    const P_REF: f64 = 20e-6;
    let pi = std::f64::consts::PI;
    let spl_1w = spl_2v83 - 10.0 * (2.83f64 * 2.83 / re).log10();
    let eta0 = 10f64.powf(spl_1w / 10.0) * 2.0 * pi * P_REF * P_REF / (RHO * C);
    eta0 * C.powi(3) * qes / (4.0 * pi * pi * fs.powi(3)) * 1e3
}

/// A tweeter from a sheet without Vas or Xmax: Vas from the sensitivity,
/// Xmax 0 (unknown: no excursion limit; the thermal limit still applies).
#[allow(clippy::too_many_arguments)]
fn tweeter(name: &str, source: &str, re: f64, le: f64, fs: f64, qms: f64, qes: f64, sd: f64, pe: f64, spl: f64) -> DriverPreset {
    ts(name, source, re, le, fs, qms, qes, vas_from_sensitivity(spl, re, fs, qes), sd, 0.0, pe, spl)
}

/// All drivers, in UI order.
pub fn all() -> Vec<DriverPreset> {
    vec![
        ts("Dayton Audio RS180-8", "Dayton Audio spec sheet RS180-8 (2016-06)", 6.4, 0.73, 35.7, 1.22, 0.42, 24.4, 124.7, 6.0, 60.0, 87.1),
        ts("SB Acoustics SB17NRX2C35-8", "SB Acoustics datasheet SB17NRX2C35-8 rev. 2 (2019-01-28)", 5.7, 0.15, 36.5, 4.55, 0.47, 27.0, 118.0, 5.5, 50.0, 87.0),
        ts("Scan-Speak 18W/8531G00", "Scan-Speak Revelator datasheet 18W/8531G00 (2021-01-07)", 5.8, 0.35, 28.0, 5.10, 0.39, 58.2, 157.0, 6.5, 60.0, 87.0),
        ts("Peerless SDS-P830657", "Tymphany product sheet SDS-P830657 Rev1 MP1 (2025-07)", 5.9, 0.591, 48.0, 2.67, 0.565, 20.1, 141.0, 5.46, 60.0, 89.0),
        ts("Dayton Audio DC160-8", "Dayton Audio spec sheet DC160-8", 6.6, 2.26, 35.7, 3.46, 0.38, 17.9, 134.8, 3.15, 50.0, 86.1),
        ts("Dayton Audio RSS265HF-4", "Dayton Audio spec sheet RSS265HF-4 (2020-02)", 3.5, 0.96, 25.6, 3.06, 0.53, 54.0, 356.3, 12.3, 350.0, 87.8),
        // Tweeters: use them in a slot with `chamber: sealed` and a high-pass.
        tweeter(
            "Dayton Audio ND25FA-4",
            "Dayton Audio product page ND25FA-4 (product 1196): 90 dB @ 2.83 V/1 m, 2.5-20 kHz, cutout Ø45 mm, Ø66 mm overall; Vas and Xmax not given (Vas from the sensitivity)",
            3.2,
            0.03,
            1350.0,
            3.87,
            2.61,
            7.5,
            20.0,
            90.0,
        ),
        tweeter(
            "Dayton Audio DC28F-8",
            "Dayton Audio product page DC28F-8 (product 29): 89 dB @ 1 W/1 m (taken as 2.83 V), crossover as low as 1.8 kHz, cutout Ø74 mm, Ø110 mm overall; Vas and Xmax not given (Vas from the sensitivity)",
            5.4,
            0.09,
            834.0,
            0.81,
            1.33,
            6.6,
            50.0,
            89.0,
        ),
    ]
}

/// Built-in passive radiators.
pub fn radiators() -> Vec<RadiatorPreset> {
    vec![RadiatorPreset {
        name: "Dayton Audio RSS265-PR".into(),
        // Published Rms (11.02 kg/s) disagrees with Fs/Mms/Qms; Qmp is used.
        source: "Dayton Audio spec sheet RSS265-PR (2025-10-13); xmax is Xmech".into(),
        pr: PassiveRadiator { count: 1, sp: 356.3, fp: None, vap: None, mmp: Some(200.0), cmp: Some(0.33), rmp: None, qmp: 4.92, xmax: 24.0 },
    }]
}

pub fn by_name(name: &str) -> Option<DriverPreset> {
    all().into_iter().find(|d| d.name == name)
}
