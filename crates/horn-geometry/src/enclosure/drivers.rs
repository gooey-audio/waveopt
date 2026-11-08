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
            nonlinear: None,
        },
    }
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
