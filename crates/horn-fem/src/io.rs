//! Input parsing (`{design, structure}` or a design carrying `structure`)
//! and compact field encoding for the output.

use horn_geometry::enclosure::EnclosureDesign;
use serde_json::Value;

use crate::settings::Settings;

/// dB re 1 µm/s ↔ u16: `round((dB − OFFSET_DB) / SCALE_DB)`, clamped.
pub const SCALE_DB: f64 = 0.1;
pub const OFFSET_DB: f64 = -60.0;

pub struct Input {
    /// The design JSON as given (with `structure` removed).
    pub raw: Value,
    pub design: EnclosureDesign,
    pub structure: Option<Value>,
}

/// Accepts `{design, structure?}` or a bare design with `design.structure`.
pub fn parse(v: &Value) -> Result<Input, String> {
    let (mut raw, outer) = match v.get("design") {
        Some(d) if d.is_object() => (d.clone(), v.get("structure").cloned()),
        _ => (v.clone(), None),
    };
    if !raw.is_object() {
        return Err("design must be a JSON object".into());
    }
    let inner = raw.as_object_mut().unwrap().remove("structure");
    let structure = outer.or(inner).filter(|s| !s.is_null());
    let design: EnclosureDesign = serde_json::from_value(raw.clone()).map_err(|e| format!("parsing enclosure design: {e}"))?;
    Ok(Input { raw, design, structure })
}

/// Settings plus every problem found (empty when valid).
pub fn settings(input: &Input) -> Result<Settings, String> {
    Settings::from_value(input.structure.as_ref())
}

pub fn db_to_u16(db: f64) -> u16 {
    ((db - OFFSET_DB) / SCALE_DB).round().clamp(0.0, 65535.0) as u16
}

pub fn u16_to_db(v: u16) -> f64 {
    v as f64 * SCALE_DB + OFFSET_DB
}

/// Velocity magnitude (m/s, RMS) in dB re 1 µm/s.
pub fn velocity_db(v: f64) -> f64 {
    20.0 * (v.max(1e-12) / 1e-6).log10()
}

const B64: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

pub fn base64(bytes: &[u8]) -> String {
    let mut out = String::with_capacity(bytes.len().div_ceil(3) * 4);
    for chunk in bytes.chunks(3) {
        let b = [chunk[0], *chunk.get(1).unwrap_or(&0), *chunk.get(2).unwrap_or(&0)];
        let n = (b[0] as u32) << 16 | (b[1] as u32) << 8 | b[2] as u32;
        for i in 0..4 {
            if i <= chunk.len() {
                out.push(B64[(n >> (18 - 6 * i) & 63) as usize] as char);
            } else {
                out.push('=');
            }
        }
    }
    out
}

pub fn encode_u16(values: &[u16]) -> String {
    let bytes: Vec<u8> = values.iter().flat_map(|v| v.to_le_bytes()).collect();
    base64(&bytes)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn base64_matches_rfc4648() {
        assert_eq!(base64(b""), "");
        assert_eq!(base64(b"f"), "Zg==");
        assert_eq!(base64(b"fo"), "Zm8=");
        assert_eq!(base64(b"foo"), "Zm9v");
        assert_eq!(base64(b"foobar"), "Zm9vYmFy");
    }

    #[test]
    fn u16_round_trip() {
        for db in [-60.0, -12.34, 0.0, 47.25, 120.0] {
            assert!((u16_to_db(db_to_u16(db)) - db).abs() <= 0.05 + 1e-12);
        }
        assert_eq!(db_to_u16(-100.0), 0);
        assert_eq!(encode_u16(&[1, 256]), base64(&[1, 0, 0, 1]));
    }
}
