// Vercel Routing Middleware: pages that are not public yet. /design (the
// generative styling page) and its own script and style chunks answer 404
// unless the signed-in account has the `design` flag, so on the hosted site
// the page does not exist for anyone else. Granting the flag:
// `node scripts/db.mjs grant <email> design`. Local dev (Vite, the Python
// server) does not run this; there every flag is on.

import { FLAGS } from "./api/_lib/flags.js";
import { authConfigured, currentUser } from "./api/_lib/session.js";

export const config = {
  matcher: ["/design", "/design.html", "/design/:path*", "/assets/design-:file"],
  runtime: "nodejs",
};

const notFound = () => new Response("Not found", { status: 404, headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" } });

export default async function middleware(request: Request): Promise<Response | undefined> {
  if (!authConfigured()) return notFound();
  const user = await currentUser(request).catch(() => null);
  if (!user?.flags.includes(FLAGS.design)) return notFound();
  return undefined; // continue to the page
}
