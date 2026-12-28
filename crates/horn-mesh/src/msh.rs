//! Labelled analysis meshes: a Gmsh `.msh` saying which triangles belong to
//! which surface, and a `.waveopt` JSON file saying what each surface does.
//!
//! The mesh is ASCII Gmsh 2.2 with triangles only, in mm, which Boundary Lab
//! also reads. `python/waveopt_studio/{msh,case}.py` read the pair back.

use std::collections::{BTreeMap, BTreeSet};
use std::fmt::Write;

use horn_geometry::waveguide::symmetry::Symmetry;
use serde::Serialize;
use sha2::{Digest, Sha256};

use crate::cabinet_bem::{TAG_CONE_BASE, TAG_PORT as TAG_PORT_BASE};
use crate::waveguide_mesh::{
    TaggedMesh, TAG_CONE, TAG_ENCLOSURE, TAG_FRONT, TAG_HORN, TAG_LENS, TAG_OUTER, TAG_PORT, TAG_SOURCE,
};

pub const FORMAT: &str = "waveopt";
pub const VERSION: u32 = 1;

/// Surface name of a mesh tag; the same table as `beat/request.py` and
/// `web/src/bem/pipeline.ts`.
pub fn tag_name(tag: u32) -> String {
    let numbered = |base: u32, name: &str| if tag == base { name.to_string() } else { format!("{name}{}", tag - base + 1) };
    match tag {
        TAG_HORN => "horn".into(),
        TAG_SOURCE => "source".into(),
        TAG_ENCLOSURE => "enclosure".into(),
        TAG_FRONT => "front".into(),
        TAG_OUTER => "outer".into(),
        TAG_CONE => "cone".into(),
        TAG_PORT => "port".into(),
        TAG_LENS => "lens".into(),
        t if (TAG_CONE_BASE..TAG_CONE_BASE + 10).contains(&t) => numbered(TAG_CONE_BASE, "cone"),
        t if (TAG_PORT_BASE..TAG_PORT_BASE + 10).contains(&t) => numbered(TAG_PORT_BASE, "port"),
        t => format!("tag{t}"),
    }
}

/// [`tag_name`] for every tag used in the mesh.
pub fn default_names(mesh: &TaggedMesh) -> BTreeMap<u32, String> {
    mesh.tags.iter().map(|&t| (t, tag_name(t))).collect()
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Boundary {
    Rigid,
    Moving,
}

/// How a source moves. Tagged, so other kinds can be added.
#[derive(Debug, Clone, PartialEq, Serialize)]
#[serde(tag = "kind", rename_all = "lowercase")]
pub enum Motion {
    /// 1 m/s along each triangle's outward normal.
    Normal,
}

/// Surfaces driven together at 1 m/s.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Excitation {
    pub id: String,
    pub surfaces: Vec<String>,
    pub motion: Motion,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Observation {
    /// Centre of the observation arcs, in mesh coordinates.
    pub origin_mm: [f64; 3],
    pub front: String,
    pub up: String,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct MeshRef {
    pub file: String,
    pub sha256: String,
    pub units: &'static str,
    pub symmetry: Symmetry,
}

/// Contents of a `.waveopt` file.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Case {
    pub format: &'static str,
    pub version: u32,
    pub mesh: MeshRef,
    pub observation: Observation,
    pub boundaries: BTreeMap<String, Boundary>,
    pub excitations: Vec<Excitation>,
}

/// The two files, ready to write side by side.
#[derive(Debug, Clone)]
pub struct Pair {
    pub msh_name: String,
    pub msh: String,
    pub waveopt_name: String,
    pub waveopt: String,
}

/// Write the mesh as Gmsh 2.2 text. Every tag in use needs a distinct name;
/// names without triangles are left out.
pub fn write_msh(mesh: &TaggedMesh, names: &BTreeMap<u32, String>) -> Result<String, String> {
    if mesh.triangles.is_empty() {
        return Err("mesh has no triangles".into());
    }
    if mesh.tags.len() != mesh.triangles.len() {
        return Err(format!("{} tags for {} triangles", mesh.tags.len(), mesh.triangles.len()));
    }
    if let Some(i) = mesh.vertices.iter().position(|v| v.iter().any(|x| !x.is_finite())) {
        return Err(format!("vertex {i} is not finite"));
    }
    let used: BTreeSet<u32> = mesh.tags.iter().copied().collect();
    let mut seen = BTreeSet::new();
    let mut s = String::from("$MeshFormat\n2.2 0 8\n$EndMeshFormat\n$PhysicalNames\n");
    let _ = writeln!(s, "{}", used.len());
    for &tag in &used {
        let name = names.get(&tag).ok_or_else(|| format!("tag {tag} has no surface name"))?;
        if tag == 0 {
            return Err(format!("surface '{name}': tag 0 means untagged in Gmsh"));
        }
        if name.trim().is_empty() || name.contains('"') || name.chars().any(char::is_control) {
            return Err(format!("surface name {name:?} is empty or has quotes or control characters"));
        }
        if !seen.insert(name) {
            return Err(format!("surface '{name}' names more than one tag"));
        }
        let _ = writeln!(s, "2 {tag} \"{name}\"");
    }
    let _ = writeln!(s, "$EndPhysicalNames\n$Nodes\n{}", mesh.vertices.len());
    for (i, v) in mesh.vertices.iter().enumerate() {
        // `{:?}` is the shortest text that parses back to the same f64.
        let _ = writeln!(s, "{} {:?} {:?} {:?}", i + 1, v[0], v[1], v[2]);
    }
    let _ = writeln!(s, "$EndNodes\n$Elements\n{}", mesh.triangles.len());
    for (i, (t, tag)) in mesh.triangles.iter().zip(&mesh.tags).enumerate() {
        if t.iter().any(|&k| k as usize >= mesh.vertices.len()) {
            return Err(format!("surface '{}': triangle {i} uses a missing vertex", names[tag]));
        }
        // Type 2 = triangle; two tags: physical group, geometrical entity.
        let _ = writeln!(s, "{} 2 2 {tag} {tag} {} {} {}", i + 1, t[0] + 1, t[1] + 1, t[2] + 1);
    }
    s.push_str("$EndElements\n");
    Ok(s)
}

/// Write `<stem>.msh` and `<stem>.waveopt`. Surfaces named by an excitation
/// are moving, all others rigid.
pub fn write_pair(
    stem: &str,
    mesh: &TaggedMesh,
    names: &BTreeMap<u32, String>,
    observation: Observation,
    excitations: Vec<Excitation>,
) -> Result<Pair, String> {
    if stem.is_empty() || stem.contains(['/', '\\']) {
        return Err(format!("{stem:?} is not a file name"));
    }
    let report = mesh.edge_report();
    if !report.is_closed() {
        return Err(format!("mesh is not closed: {report:?}"));
    }
    if mesh.signed_volume() <= 0.0 {
        return Err("mesh is wound inwards".into());
    }
    let msh = write_msh(mesh, names)?;
    let mut boundaries: BTreeMap<String, Boundary> =
        mesh.tags.iter().map(|t| (names[t].clone(), Boundary::Rigid)).collect();
    if excitations.is_empty() {
        return Err("no excitations: nothing moves".into());
    }
    let mut ids = BTreeSet::new();
    for e in &excitations {
        if e.id.trim().is_empty() || !ids.insert(&e.id) {
            return Err(format!("excitation id {:?} is empty or repeated", e.id));
        }
        if e.surfaces.is_empty() {
            return Err(format!("excitation '{}' has no surfaces", e.id));
        }
        for name in &e.surfaces {
            match boundaries.get_mut(name) {
                None => return Err(format!("surface '{name}' (excitation '{}') has no triangles", e.id)),
                Some(Boundary::Moving) => return Err(format!("surface '{name}' is driven more than once")),
                Some(b) => *b = Boundary::Moving,
            }
        }
    }
    let msh_name = format!("{stem}.msh");
    let case = Case {
        format: FORMAT,
        version: VERSION,
        mesh: MeshRef {
            file: msh_name.clone(),
            sha256: format!("{:x}", Sha256::digest(msh.as_bytes())),
            units: "mm",
            symmetry: mesh.symmetry,
        },
        observation,
        boundaries,
        excitations,
    };
    let waveopt = serde_json::to_string_pretty(&case).map_err(|e| e.to_string())? + "\n";
    Ok(Pair { msh_name, msh, waveopt_name: format!("{stem}.waveopt"), waveopt })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::waveguide_mesh::{bem_body, MeshSizing};
    use horn_geometry::waveguide::presets;

    /// A box with a different tag on each triangle and coordinates that need
    /// all 17 digits or an exponent.
    fn tagged_box() -> TaggedMesh {
        let (x, y, z) = ([-1.0 / 3.0, 0.1 + 0.2], [-1e-17, 200.0 / 7.0], [-60.123456789012345, 1e-7]);
        let vertices = (0..8).map(|i| [x[i & 1], y[i >> 1 & 1], z[i >> 2 & 1]]).collect();
        let triangles = vec![
            [0, 2, 3], [0, 3, 1], [4, 5, 7], [4, 7, 6], [0, 1, 5], [0, 5, 4],
            [2, 6, 7], [2, 7, 3], [0, 4, 6], [0, 6, 2], [1, 3, 7], [1, 7, 5],
        ];
        let tags = vec![1, 2, 3, 4, 5, 31, 10, 11, 20, 21, 12, 30];
        TaggedMesh { vertices, triangles, tags, symmetry: Symmetry::Off }
    }

    fn observation() -> Observation {
        Observation { origin_mm: [0.0, 0.0, 77.578], front: "+Z".into(), up: "+Y".into() }
    }

    fn drive(id: &str, surfaces: &[&str]) -> Excitation {
        Excitation { id: id.into(), surfaces: surfaces.iter().map(|s| s.to_string()).collect(), motion: Motion::Normal }
    }

    /// `python/tests/test_msh.py` reads the same files. After a deliberate
    /// format change, rewrite them with `UPDATE_FIXTURES=1 cargo test -p horn-mesh msh`.
    #[test]
    fn matches_the_fixture_shared_with_python() {
        let mesh = tagged_box();
        let ex = vec![drive("hf", &["source"]), drive("mid", &["cone", "cone2"])];
        let pair = write_pair("tagged_box", &mesh, &default_names(&mesh), observation(), ex).unwrap();
        let expected = serde_json::json!({"mesh": mesh, "names": default_names(&mesh)});
        let expected = serde_json::to_string_pretty(&expected).unwrap() + "\n";
        let dir = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../python/tests/fixtures/msh");
        for (name, text) in [(pair.msh_name, pair.msh), (pair.waveopt_name, pair.waveopt), ("tagged_box.json".into(), expected)] {
            let path = dir.join(name);
            if std::env::var_os("UPDATE_FIXTURES").is_some() {
                std::fs::create_dir_all(&dir).unwrap();
                std::fs::write(&path, &text).unwrap();
            }
            assert_eq!(std::fs::read_to_string(&path).unwrap(), text, "{}", path.display());
        }
    }

    #[test]
    fn every_preset_writes_a_pair() {
        for d in presets::all() {
            let m = bem_body(&d, &MeshSizing::quick());
            let p = write_pair("horn", &m, &default_names(&m), observation(), vec![drive("hf", &["source"])]);
            assert!(p.is_ok(), "{}: {:?}", d.name, p.err());
        }
    }

    #[test]
    fn rejects_bad_labels_and_meshes() {
        let mesh = tagged_box();
        let names = default_names(&mesh);
        let fail = |mesh: &TaggedMesh, names: &BTreeMap<u32, String>, ex: Vec<Excitation>| {
            write_pair("box", mesh, names, observation(), ex).unwrap_err()
        };
        let hf = || vec![drive("hf", &["source"])];
        assert!(fail(&mesh, &names, vec![drive("hf", &["tap"])]).contains("'tap'"));
        assert!(fail(&mesh, &names, vec![drive("a", &["source"]), drive("b", &["source"])]).contains("'source'"));
        assert!(fail(&mesh, &names, vec![drive("a", &["source"]), drive("a", &["cone"])]).contains("repeated"));
        assert!(fail(&mesh, &names, vec![]).contains("nothing moves"));

        let mut n = names.clone();
        n.remove(&31);
        assert!(fail(&mesh, &n, hf()).contains("tag 31"));
        n.insert(31, "horn".into());
        assert!(fail(&mesh, &n, hf()).contains("'horn'"));
        n.insert(31, "a\"b".into());
        assert!(fail(&mesh, &n, hf()).contains("quotes"));

        let mut open = mesh.clone();
        open.triangles.pop();
        open.tags.pop();
        assert!(fail(&open, &names, hf()).contains("not closed"));
        let mut inward = mesh.clone();
        inward.triangles.iter_mut().for_each(|t| t.swap(1, 2));
        assert!(fail(&inward, &names, hf()).contains("inwards"));
    }
}
