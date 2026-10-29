//! Note names, scales and fingering charts.

use super::design::{Chart, OcarinaDesign, Scale};

const NAMES: [&str; 12] = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];

/// MIDI number of a note name ("C5", "F#4", "Bb4"; C4 = 60).
pub fn midi(name: &str) -> Option<i32> {
    let s = name.trim();
    let mut chars = s.chars();
    let letter = chars.next()?.to_ascii_uppercase();
    let base = match letter {
        'C' => 0,
        'D' => 2,
        'E' => 4,
        'F' => 5,
        'G' => 7,
        'A' => 9,
        'B' => 11,
        _ => return None,
    };
    let rest: String = chars.collect();
    let (acc, oct) = match rest.chars().next() {
        Some('#') | Some('♯') => (1, &rest[rest.char_indices().nth(1).map_or(rest.len(), |(i, _)| i)..]),
        Some('b') | Some('♭') => (-1, &rest[rest.char_indices().nth(1).map_or(rest.len(), |(i, _)| i)..]),
        _ => (0, rest.as_str()),
    };
    let octave: i32 = oct.trim().parse().ok()?;
    Some(12 * (octave + 1) + base + acc)
}

/// Note name (sharps) of a MIDI number.
pub fn name(midi: i32) -> String {
    format!("{}{}", NAMES[midi.rem_euclid(12) as usize], midi.div_euclid(12) - 1)
}

/// Equal-tempered frequency (Hz).
pub fn hz(midi: i32, a4: f64) -> f64 {
    a4 * 2f64.powf((midi - 69) as f64 / 12.0)
}

/// Semitone steps of one octave of a scale (from the tonic, ascending).
fn steps(scale: Scale) -> &'static [i32] {
    match scale {
        Scale::Major => &[0, 2, 4, 5, 7, 9, 11],
        Scale::NaturalMinor => &[0, 2, 3, 5, 7, 8, 10],
        Scale::MajorPentatonic => &[0, 2, 4, 7, 9],
        Scale::MinorPentatonic => &[0, 3, 5, 7, 10],
        Scale::Chromatic => &[0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11],
        Scale::Custom => &[0],
    }
}

/// The first `count` notes of a scale from `tonic` (MIDI).
pub fn scale_notes(tonic: i32, scale: Scale, count: usize) -> Vec<i32> {
    let s = steps(scale);
    (0..count).map(|k| tonic + 12 * (k / s.len()) as i32 + s[k % s.len()]).collect()
}

/// English 4-hole pendant chart: open holes per scale degree, holes sized
/// small → large (0..3), one octave. Found by searching hole sizes and
/// subsets for a major scale; with one size per hole the best fit is
/// about ±12 cents, which players bend in with breath.
pub const ENGLISH4: [&[usize]; 8] = [&[], &[0], &[1], &[0, 1], &[2], &[1, 2], &[0, 1, 3], &[2, 3]];

/// One playable fingering.
#[derive(Debug, Clone, PartialEq, serde::Serialize, serde::Deserialize)]
pub struct Fingering {
    pub note: String,
    pub midi: i32,
    pub target_hz: f64,
    /// Open hole indices.
    pub open: Vec<usize>,
}

/// Fingerings with their target notes, lowest first. Invalid hole indices
/// are dropped; charts longer than the scale are truncated.
pub fn fingerings(d: &OcarinaDesign) -> Vec<Fingering> {
    let t = &d.tuning;
    let n_holes = d.holes.len();
    let sets: Vec<Vec<usize>> = match t.chart {
        Chart::Linear => (0..=n_holes).map(|k| (0..k).collect()).collect(),
        Chart::English4 => ENGLISH4.iter().map(|s| s.iter().copied().filter(|&h| h < n_holes).collect()).collect(),
        Chart::Custom => t.fingerings.iter().map(|s| s.iter().copied().filter(|&h| h < n_holes).collect()).collect(),
    };
    let mut count = sets.len();
    if t.note_count > 0 {
        count = count.min(t.note_count);
    }
    let notes: Vec<i32> = if t.scale == Scale::Custom {
        t.notes.iter().filter_map(|n| midi(n)).collect()
    } else {
        match midi(&t.tonic) {
            Some(m) => scale_notes(m, t.scale, count),
            None => vec![],
        }
    };
    sets.into_iter()
        .zip(notes)
        .take(count)
        .map(|(open, m)| Fingering { note: name(m), midi: m, target_hz: hz(m, t.a4), open })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn note_names_round_trip() {
        assert_eq!(midi("A4"), Some(69));
        assert_eq!(midi("C4"), Some(60));
        assert_eq!(midi("Bb4"), Some(70));
        assert_eq!(midi("F#5"), Some(78));
        assert_eq!(name(72), "C5");
        assert!((hz(72, 440.0) - 523.2511).abs() < 1e-3);
        assert_eq!(midi("H2"), None);
    }

    #[test]
    fn major_scale_crosses_octave() {
        let c5 = midi("C5").unwrap();
        let notes: Vec<String> = scale_notes(c5, Scale::Major, 9).into_iter().map(name).collect();
        assert_eq!(notes, ["C5", "D5", "E5", "F5", "G5", "A5", "B5", "C6", "D6"]);
    }
}
