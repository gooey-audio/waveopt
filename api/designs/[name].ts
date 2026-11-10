import { parseDesign, remove, save } from "../_lib/designs.js";
import { handle, json } from "../_lib/http.js";
import { requireSameOrigin, requireUser } from "../_lib/session.js";

function nameOf(request: Request): string {
  return decodeURIComponent(new URL(request.url).pathname.split("/").pop() ?? "");
}

export function PUT(request: Request): Promise<Response> {
  return handle(async () => {
    requireSameOrigin(request);
    const user = await requireUser(request);
    const design = parseDesign(await request.text());
    return json({ ok: true, name: await save(user.id, nameOf(request), design) });
  });
}

export function DELETE(request: Request): Promise<Response> {
  return handle(async () => {
    requireSameOrigin(request);
    const user = await requireUser(request);
    await remove(user.id, nameOf(request));
    return json({ ok: true });
  });
}
