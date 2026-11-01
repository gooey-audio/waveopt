//! Curated panel materials. Values are typical, illustrative figures for
//! design comparisons, not certified data: measure the actual sheet (and
//! its damping) before relying on absolute levels.
//!
//! `e1` runs along the face grain (panel `u` with `grain: 0`); orthotropic
//! entries give the cross-grain modulus and the shear moduli.

use serde::Serialize;

#[derive(Debug, Clone, Copy, Serialize)]
pub struct OrthotropicData {
    pub e2_pa: f64,
    pub g12_pa: f64,
    pub g13_pa: Option<f64>,
    pub g23_pa: Option<f64>,
}

#[derive(Debug, Clone, Copy, Serialize)]
pub struct MaterialData {
    pub id: &'static str,
    pub name: &'static str,
    pub young_pa: f64,
    pub poisson: f64,
    pub density_kg_m3: f64,
    pub loss_factor: f64,
    pub orthotropic: Option<OrthotropicData>,
    pub source: &'static str,
}

const WOOD_HANDBOOK: &str = "USDA Forest Products Laboratory, Wood Handbook FPL-GTR-190 (2010), tables 4-3a, 5-1, 5-2; loss factor after Cremer & Heckl";
const PANEL_DATASHEETS: &str = "typical manufacturer datasheet values (EN 622-5 / EN 312 boards); loss factor after Cremer & Heckl";
const PLYWOOD: &str = "typical birch/softwood plywood datasheet values (EN 636), Wood Handbook ch. 12; loss factor after Cremer & Heckl";

const fn iso(id: &'static str, name: &'static str, young_pa: f64, poisson: f64, density_kg_m3: f64, loss_factor: f64, source: &'static str) -> MaterialData {
    MaterialData { id, name, young_pa, poisson, density_kg_m3, loss_factor, orthotropic: None, source }
}

#[allow(clippy::too_many_arguments)]
const fn ortho(id: &'static str, name: &'static str, e1: f64, e2: f64, g12: f64, poisson: f64, density_kg_m3: f64, loss_factor: f64, source: &'static str) -> MaterialData {
    MaterialData {
        id,
        name,
        young_pa: e1,
        poisson,
        density_kg_m3,
        loss_factor,
        orthotropic: Some(OrthotropicData { e2_pa: e2, g12_pa: g12, g13_pa: None, g23_pa: None }),
        source,
    }
}

pub const MATERIALS: &[MaterialData] = &[
    iso("mdf", "MDF", 3.0e9, 0.30, 750.0, 0.04, PANEL_DATASHEETS),
    iso("mdf_hd", "High-density MDF", 4.0e9, 0.30, 850.0, 0.035, PANEL_DATASHEETS),
    iso("hdf", "HDF", 5.0e9, 0.30, 950.0, 0.03, PANEL_DATASHEETS),
    iso("particleboard", "Particleboard", 2.5e9, 0.30, 650.0, 0.04, PANEL_DATASHEETS),
    ortho("baltic_birch", "Baltic birch plywood", 9.0e9, 5.0e9, 0.7e9, 0.30, 680.0, 0.015, PLYWOOD),
    ortho("plywood_generic", "Softwood plywood", 7.0e9, 4.0e9, 0.5e9, 0.30, 550.0, 0.02, PLYWOOD),
    ortho("oak", "White oak (flat sawn)", 12.3e9, 2.0e9, 1.06e9, 0.37, 750.0, 0.01, WOOD_HANDBOOK),
    ortho("maple", "Sugar maple (flat sawn)", 12.6e9, 1.66e9, 1.4e9, 0.42, 705.0, 0.01, WOOD_HANDBOOK),
    ortho("pine", "Eastern white pine (flat sawn)", 8.5e9, 0.66e9, 0.56e9, 0.33, 400.0, 0.012, WOOD_HANDBOOK),
    iso("aluminium_6061", "Aluminium 6061-T6", 68.9e9, 0.33, 2700.0, 0.001, "ASM Aerospace Specification Metals datasheet; loss factor after Cremer & Heckl"),
    iso("acrylic", "Acrylic (PMMA)", 3.2e9, 0.37, 1180.0, 0.04, "typical PMMA sheet datasheet values; loss factor after Cremer & Heckl"),
    iso("polycarbonate", "Polycarbonate", 2.4e9, 0.37, 1200.0, 0.015, "typical polycarbonate sheet datasheet values; loss factor after Cremer & Heckl"),
    iso("concrete", "Concrete", 30.0e9, 0.20, 2400.0, 0.01, "Eurocode 2 C30/37 secant modulus; loss factor after Cremer & Heckl"),
];

pub fn by_id(id: &str) -> Option<&'static MaterialData> {
    MATERIALS.iter().find(|m| m.id == id)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn materials_have_unique_ids_and_physical_orthotropy() {
        for (i, m) in MATERIALS.iter().enumerate() {
            assert!(MATERIALS[..i].iter().all(|o| o.id != m.id), "duplicate {}", m.id);
            if let Some(o) = m.orthotropic {
                // Positive-definite in-plane compliance: ν12² < E1/E2.
                assert!(m.poisson * m.poisson < m.young_pa / o.e2_pa, "{}", m.id);
            }
        }
        assert_eq!(by_id("mdf").unwrap().young_pa, 3.0e9);
    }
}
