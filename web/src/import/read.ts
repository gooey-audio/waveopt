// Triangles of a mesh file. Runs on the page: 3MF needs its XML parser.

import type { BufferGeometry, Object3D } from "three";

export const MAX_BYTES = 200 * 1024 * 1024;

/** xyz of every triangle corner, in the file's units. */
export async function readMesh(file: File): Promise<Float32Array> {
  if (file.size > MAX_BYTES) throw new Error(`the file is larger than ${MAX_BYTES / 1024 / 1024} MB`);
  const ext = file.name.toLowerCase().match(/\.([^.]+)$/)?.[1] ?? "";
  if (!["stl", "3mf", "obj", "ply"].includes(ext)) throw new Error(`unsupported file type .${ext}: use .stl, .3mf, .obj or .ply`);
  try {
    return await parse(file, ext);
  } catch (e) {
    console.warn(e);
    throw new Error(`this is not a readable .${ext} file`);
  }
}

async function parse(file: File, ext: string): Promise<Float32Array> {
  switch (ext) {
    case "stl": {
      const { STLLoader } = await import("three/examples/jsm/loaders/STLLoader.js");
      return corners(new STLLoader().parse(await file.arrayBuffer()));
    }
    case "ply": {
      const { PLYLoader } = await import("three/examples/jsm/loaders/PLYLoader.js");
      return corners(new PLYLoader().parse(await file.arrayBuffer()));
    }
    case "obj": {
      const { OBJLoader } = await import("three/examples/jsm/loaders/OBJLoader.js");
      return scene(new OBJLoader().parse(await file.text()));
    }
    default: {
      const { ThreeMFLoader } = await import("three/examples/jsm/loaders/3MFLoader.js");
      return scene(new ThreeMFLoader().parse(await file.arrayBuffer()));
    }
  }
}

function corners(g: BufferGeometry): Float32Array {
  const soup = g.index ? g.toNonIndexed() : g;
  const p = soup.getAttribute("position");
  if (!p) throw new Error("no triangles found in the file");
  const out = new Float32Array(3 * p.count);
  for (let i = 0; i < p.count; i++) out.set([p.getX(i), p.getY(i), p.getZ(i)], 3 * i);
  return out;
}

/** Every mesh of a scene, where its parts put it. */
function scene(root: Object3D): Float32Array {
  root.updateMatrixWorld(true);
  const parts: Float32Array[] = [];
  root.traverse((o) => {
    const m = o as Object3D & { isMesh?: boolean; geometry: BufferGeometry };
    if (!m.isMesh) return;
    const p = corners(m.geometry.clone().applyMatrix4(m.matrixWorld));
    // A mirrored part comes out inside-out.
    if (m.matrixWorld.determinant() < 0) for (let i = 0; i < p.length; i += 9) for (let k = 3; k < 6; k++) [p[i + k], p[i + k + 3]] = [p[i + k + 3], p[i + k]];
    parts.push(p);
  });
  const out = new Float32Array(parts.reduce((n, p) => n + p.length, 0));
  let at = 0;
  for (const p of parts) {
    out.set(p, at);
    at += p.length;
  }
  return out;
}
