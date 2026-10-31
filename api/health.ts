// Hosted (Vercel) health: what this deployment can do. The local studio
// server answers the same route with the full feature list.
import { token } from "./_lib/blob.js";
import { json } from "./_lib/designs.js";

export function GET(): Response {
  const designs = token() !== null;
  return json({
    ok: true,
    hosted: true,
    // "export" = STL export (api/export/stl.ts): whole body, halves,
    // quarters and the TPU casting mould (halves or quadrants). Cabinet BEM still needs the local
    // studio server.
    features: designs ? ["export", "designs"] : ["export"],
    notes: designs ? {} : { designs: "no Blob store connected to this deployment (BLOB_READ_WRITE_TOKEN is not set)" },
  });
}
