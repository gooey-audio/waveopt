// Hosted STL export: a port of python/waveopt_studio/export.py for Vercel.
//
// The print body comes from horn-wasm (the same Rust code the local studio
// shells out to via `horn-cli`), and mounting holes are cut with manifold3d
// exactly like the Python server does, so the bytes match a local export.
// Halves and quarters (split=2/4) still need the local studio server: the
// seam cutting and dowel sockets live in python/waveopt_studio/split.py.

import { createRequire } from "node:module";
import ManifoldModule from "manifold-3d";
import { json } from "../_lib/designs.js";

const require = createRequire(import.meta.url);

const STL_HEADER = "WaveOpt Studio waveguide (mm)";
const SEGMENTS = 32;

interface MeshBuffers {
  positions: Float32Array;
  indices: Uint32Array;
  info: string;
  free(): void;
}

interface Hole {
  center: [number, number];
  z0: number;
  z1: number;
  diameter: number;
  countersink?: [number, number];
}

interface HornWasm {
  print_mesh(designJson: string, detail: number): MeshBuffers;
}

// The wasm-bindgen nodejs glue is CommonJS (renamed to .cjs by the build
// script so it does not fight the root package's "type": "module").
let hornModule: HornWasm | null = null;
function horn(): HornWasm {
  hornModule ??= require("../_lib/wasm/horn_wasm.cjs") as HornWasm;
  return hornModule;
}

// Instantiating the CSG wasm costs ~100 ms; keep it warm across invocations.
type ManifoldApi = Awaited<ReturnType<typeof ManifoldModule>>;
let manifoldPromise: Promise<ManifoldApi> | null = null;
function manifold(): Promise<ManifoldApi> {
  manifoldPromise ??= ManifoldModule().then((m) => {
    m.setup();
    return m;
  });
  return manifoldPromise;
}

function slug(name: unknown): string {
  const s = String(name ?? "waveguide").replace(/[^A-Za-z0-9_-]+/g, "-").replace(/^-+|-+$/g, "");
  return s || "waveguide";
}

/** Binary STL, byte for byte the same layout as `stl_bytes` in export.py. */
function stlBytes(vertices: Float32Array, triangles: Uint32Array): Uint8Array {
  const count = triangles.length / 3;
  const buf = new ArrayBuffer(84 + 50 * count);
  const view = new DataView(buf);
  const header = new Uint8Array(buf, 0, 80);
  header.fill(0x20); // Python pads the header with spaces
  header.set(new TextEncoder().encode(STL_HEADER));
  view.setUint32(80, count, true);

  let at = 84;
  const v = (i: number) => [vertices[3 * i], vertices[3 * i + 1], vertices[3 * i + 2]] as const;
  for (let t = 0; t < count; t++) {
    const a = v(triangles[3 * t]);
    const b = v(triangles[3 * t + 1]);
    const c = v(triangles[3 * t + 2]);
    // Normal = normalize((b - a) × (c - a)), recomputed rather than trusted.
    const ux = b[0] - a[0];
    const uy = b[1] - a[1];
    const uz = b[2] - a[2];
    const wx = c[0] - a[0];
    const wy = c[1] - a[1];
    const wz = c[2] - a[2];
    let nx = uy * wz - uz * wy;
    let ny = uz * wx - ux * wz;
    let nz = ux * wy - uy * wx;
    const len = Math.max(Math.hypot(nx, ny, nz), 1e-20);
    nx /= len;
    ny /= len;
    nz /= len;
    for (const value of [nx, ny, nz, ...a, ...b, ...c]) {
      view.setFloat32(at, value, true);
      at += 4;
    }
    view.setUint16(at, 0, true); // attribute byte count
    at += 2;
  }
  return new Uint8Array(buf);
}

export async function POST(request: Request): Promise<Response> {
  const split = Number(new URL(request.url).searchParams.get("split") ?? "1");
  let design: any;
  try {
    design = await request.json();
  } catch {
    return json({ detail: "body is not JSON" }, 400);
  }
  if (design && design.kind === "enclosure") {
    return json({ detail: "STL export is not available for enclosure designs" }, 400);
  }
  if (split !== 1) {
    return json({ detail: "Halves and quarters need the local studio server (scripts/studio.sh)" }, 422);
  }

  // The wasm throws a plain string on validation errors, like horn-cli's stderr.
  let buffers: MeshBuffers;
  try {
    buffers = horn().print_mesh(JSON.stringify(design), 1);
  } catch (e: any) {
    return json({ detail: typeof e === "string" ? e : String(e?.message ?? e) }, 422);
  }

  const info = JSON.parse(buffers.info);
  const holes = (info.holes ?? []) as Hole[];

  try {
    const M = await manifold();
    let body = new M.Manifold(
      new M.Mesh({
        numProp: 3,
        vertProperties: new Float32Array(buffers.positions),
        triVerts: new Uint32Array(buffers.indices),
      }),
    );
    buffers.free();

    const status = String(body.status());
    if (!status.includes("NoError")) {
      body.delete();
      return json({ detail: `print body is not a valid manifold: ${status}` }, 422);
    }

    if (holes.length) {
      const cutters = holes.map((h) => {
        const r = h.diameter / 2;
        const height = h.z1 - h.z0;
        let solid = M.Manifold.cylinder(height, r, r, SEGMENTS).translate(h.center[0], h.center[1], h.z0);
        if (h.countersink) {
          const [top, depth] = h.countersink;
          solid = solid.add(
            M.Manifold.cylinder(depth + 0.01, r, top / 2, SEGMENTS).translate(h.center[0], h.center[1], h.z1 - 1 - depth),
          );
        }
        return solid;
      });
      const cutter = cutters.reduce((a, b) => a.add(b));
      const drilled = body.subtract(cutter);
      body.delete();
      cutter.delete();
      for (const c of cutters) c.delete();
      body = drilled;
    }

    const mesh = body.getMesh();
    const report = {
      ...info.report,
      final_volume_cm3: body.volume() / 1000,
      genus: body.genus(),
      triangles: body.numTri(),
      holes: holes.length,
    };
    const stl = stlBytes(mesh.vertProperties, mesh.triVerts);
    body.delete();

    return new Response(stl, {
      headers: {
        "content-type": "model/stl",
        "content-disposition": `attachment; filename="${slug(design?.name)}.stl"`,
        "x-print-report": JSON.stringify(report),
        "access-control-expose-headers": "X-Print-Report, Content-Disposition",
        "cache-control": "no-store",
      },
    });
  } catch (e: any) {
    console.error(e);
    return json({ detail: String(e?.message ?? e) }, 500);
  }
}
