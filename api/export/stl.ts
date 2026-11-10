// Hosted STL export: a port of python/waveopt_studio/export.py and split.py.
//
// The print body comes from horn-wasm (the same Rust code the local studio
// shells out to via `horn-cli`), mounting holes and seam keys are cut with
// manifold3d, and the bytes match a local export. split=1 streams one STL
// (or a "kit" zip with the stand STL / bracket drawings when the base has
// them); split=2/4 stream a zip of halves or quarters (plus the same extras);
// split=mould / mould4 stream a zip of the TPU concrete-casting mould in halves
// or quadrants (api/_lib/mould.ts). tier=preview (default) | print picks the
// surface mesh, as on the local server.

import { zipSync } from "fflate";
import { GeometryError, TIERS, type Tier, buildSolid, extraFiles, manifold, slug, stlBytes } from "../_lib/print.js";
import { exportMould } from "../_lib/mould.js";
import { exportParts } from "../_lib/split.js";
import { json } from "../_lib/designs.js";

/**
 * The file as a streamed body: Vercel caps buffered function responses at
 * 4.5 MB, and print-tier STLs and zips are 10–30 MB. Streamed responses have
 * no such cap.
 */
function streamed(bytes: Uint8Array): ReadableStream<Uint8Array> {
  const CHUNK = 1 << 20;
  let at = 0;
  return new ReadableStream({
    pull(controller) {
      if (at >= bytes.length) {
        controller.close();
        return;
      }
      controller.enqueue(bytes.subarray(at, at + CHUNK));
      at += CHUNK;
    },
  });
}

export async function POST(request: Request): Promise<Response> {
  const params = new URL(request.url).searchParams;
  const raw = params.get("split") ?? "1";
  const split = raw === "mould" || raw === "mould4" ? raw : Number(raw);
  const tier = (params.get("tier") ?? "preview") as Tier;
  let design: any;
  try {
    design = await request.json();
  } catch {
    return json({ detail: "body is not JSON" }, 400);
  }
  if (design && design.kind === "enclosure") {
    return json({ detail: "STL export is not available for enclosure designs" }, 400);
  }
  if (typeof split === "number" && ![1, 2, 4].includes(split)) {
    return json({ detail: "split must be 1, 2, 4, mould or mould4" }, 422);
  }
  if (!TIERS.includes(tier)) {
    return json({ detail: "tier must be preview or print" }, 422);
  }

  try {
    const M = await manifold();
    const stem = slug(design?.name);

    if (split === 1) {
      const { solid, info } = buildSolid(M, design, tier);
      const mesh = solid.getMesh();
      const report = {
        ...info.report,
        tier,
        final_volume_cm3: solid.volume() / 1000,
        genus: solid.genus(),
        triangles: solid.numTri(),
        holes: (info.holes ?? []).length,
      };
      const stl = stlBytes(mesh.vertProperties, mesh.triVerts);
      solid.delete();
      const extra = extraFiles(M, info, stem);
      if (Object.keys(extra.files).length) {
        const zip = zipSync({ [`${stem}.stl`]: stl, ...extra.files }, { level: 6 });
        return new Response(streamed(zip), {
          headers: {
            "content-type": "application/zip",
            "content-disposition": `attachment; filename="${stem}-kit.zip"`,
            "x-print-report": JSON.stringify({ ...report, extras: extra.reports }),
            "access-control-expose-headers": "X-Print-Report, Content-Disposition",
            "cache-control": "no-store",
          },
        });
      }
      return new Response(streamed(stl), {
        headers: {
          "content-type": "model/stl",
          "content-disposition": `attachment; filename="${stem}.stl"`,
          "x-print-report": JSON.stringify(report),
          "access-control-expose-headers": "X-Print-Report, Content-Disposition",
          "cache-control": "no-store",
        },
      });
    }

    const { zip, report } = typeof split === "string" ? exportMould(M, design, stem, split === "mould4" ? 4 : 2, tier) : exportParts(M, design, split, stem, tier);
    const kit = { mould: "tpu-mould", mould4: "tpu-mould-quadrants" }[split as string] ?? (split === 2 ? "halves" : "quarters");
    return new Response(streamed(zip), {
      headers: {
        "content-type": "application/zip",
        "content-disposition": `attachment; filename="${stem}-${kit}.zip"`,
        "x-print-report": JSON.stringify(report),
        "access-control-expose-headers": "X-Print-Report, Content-Disposition",
        "cache-control": "no-store",
      },
    });
  } catch (e: any) {
    if (e instanceof GeometryError) return json({ detail: e.message }, 422);
    console.error(e);
    return json({ detail: String(e?.message ?? e) }, 500);
  }
}
