// Binary STL from a CAD build -> an indexed mesh for the viewer, plus the B-rep face
// boundaries (from the build report's face table) drawn as lines.

export interface CadFace {
  face: number;
  type: string;
  start: number;
  count: number;
}

export interface CadMesh {
  positions: Float32Array;
  indices: Uint32Array;
  /** Line segments (x, y, z pairs) along edges where two B-rep faces meet. */
  edges: Float32Array;
  triangles: number;
}

export function base64Bytes(b64: string): Uint8Array {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

/** Decode a binary STL, welding identical vertices so smooth faces shade smoothly. */
export function decodeStl(bytes: Uint8Array, faces: CadFace[] = []): CadMesh {
  const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  if (bytes.byteLength < 84) throw new Error("STL too short");
  const n = dv.getUint32(80, true);
  if (84 + 50 * n > bytes.byteLength) throw new Error("truncated STL");
  const index = new Map<string, number>();
  const pos: number[] = [];
  const indices = new Uint32Array(3 * n);
  for (let t = 0; t < n; t++) {
    const o = 84 + 50 * t + 12;
    for (let k = 0; k < 3; k++) {
      const x = dv.getFloat32(o + 12 * k, true);
      const y = dv.getFloat32(o + 12 * k + 4, true);
      const z = dv.getFloat32(o + 12 * k + 8, true);
      const key = `${x},${y},${z}`;
      let id = index.get(key);
      if (id === undefined) {
        id = pos.length / 3;
        index.set(key, id);
        pos.push(x, y, z);
      }
      indices[3 * t + k] = id;
    }
  }
  const positions = new Float32Array(pos);
  return { positions, indices, edges: faceEdges(positions, indices, faces), triangles: n };
}

/** Segments of mesh edges whose two triangles belong to different B-rep faces. */
function faceEdges(positions: Float32Array, indices: Uint32Array, faces: CadFace[]): Float32Array {
  const n = indices.length / 3;
  const faceOf = new Int32Array(n).fill(-1);
  for (const f of faces) for (let t = f.start; t < Math.min(n, f.start + f.count); t++) faceOf[t] = f.face;
  if (!faces.length) return new Float32Array(0);
  const seen = new Map<string, number>();
  const out: number[] = [];
  for (let t = 0; t < n; t++) {
    for (let k = 0; k < 3; k++) {
      const a = indices[3 * t + k];
      const b = indices[3 * t + ((k + 1) % 3)];
      const key = a < b ? `${a}:${b}` : `${b}:${a}`;
      const other = seen.get(key);
      if (other === undefined) {
        seen.set(key, t);
        continue;
      }
      if (faceOf[other] !== faceOf[t]) out.push(positions[3 * a], positions[3 * a + 1], positions[3 * a + 2], positions[3 * b], positions[3 * b + 1], positions[3 * b + 2]);
    }
  }
  return new Float32Array(out);
}
