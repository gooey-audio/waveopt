// Vercel Routing Middleware: the acoustic field and exterior previews require Brian's verified
// session; /design (the generative styling page) and its own script and style chunks answer 404
// unless the signed-in account has the `design` flag, so on the hosted site
// the page does not exist for anyone else. Granting the flag:
// `node scripts/db.mjs grant <email> design`. Local dev (Vite, the Python
// server) does not run this; acoustic field access still requires hosted identity.

import { canUseAcousticField } from "./api/_lib/acoustic-field.js";
import { FLAGS } from "./api/_lib/flags.js";
import { authConfigured, currentUser } from "./api/_lib/session.js";

export const config = {
  matcher: [
    "/design", "/design.html", "/design/:path*", "/assets/design-:file",
    "/assets/acoustic_field-:file",
    "/exterior", "/exterior.html", "/exterior/:path*", "/exterior-preview.json", "/assets/exterior-:file",
  ],
  runtime: "nodejs",
};

const notFound = () => new Response("Not found", { status: 404, headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" } });

export default async function middleware(request: Request): Promise<Response | undefined> {
  if (!authConfigured()) return notFound();
  const user = await currentUser(request).catch(() => null);
  const path = new URL(request.url).pathname;
  // Only the design page accepts a database grant. All other matches require
  // the verified owner session, including direct requests for recorded fields.
  const design = path === "/design" || path === "/design.html" || path.startsWith("/design/") || path.startsWith("/assets/design-");
  if (design ? !user?.flags.includes(FLAGS.design) : !canUseAcousticField(user)) return notFound();
  return undefined; // continue to the page
}
