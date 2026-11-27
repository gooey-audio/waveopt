// Hosted (Vercel) health: what this deployment can do. The local studio
// server answers the same route with the full feature list. Who is signed in
// (and their flags) is /api/me.
import { token } from "./_lib/blob.js";
import { cadStatus } from "./_lib/cad.js";
import { json } from "./_lib/http.js";
import { authConfigured } from "./_lib/session.js";

export function GET(): Response {
  const accounts = authConfigured();
  const store = token() !== null;
  const features = ["export"];
  const notes: Record<string, string> = {};
  if (accounts) features.push("accounts");
  else notes.accounts = "Google sign-in is not configured on this deployment (GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, WAVEOPT_SESSION_SECRET, DATABASE_URL)";
  if (accounts && store) features.push("designs");
  else notes.designs = store ? notes.accounts : "no Blob store connected to this deployment (BLOB_READ_WRITE_TOKEN is not set)";
  // Experimental CAD view (docs/cad.md): server-owned templates only, never custom scripts.
  const cad = cadStatus();
  if (cad.ok) features.push("cad");
  else notes.cad = cad.note;
  // "export" = STL export (api/export/stl.ts): whole body, halves, quarters
  // and the TPU casting mould. Cabinet BEM still needs the local studio server.
  return json({ ok: true, hosted: true, features, notes });
}
