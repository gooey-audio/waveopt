import { handle, json, remove, save } from "../_lib/designs.js";

function nameOf(request: Request): string {
  return decodeURIComponent(new URL(request.url).pathname.split("/").pop() ?? "");
}

export function PUT(request: Request): Promise<Response> {
  return handle(async () => json({ ok: true, name: await save(nameOf(request), await request.text()) }));
}

export function DELETE(request: Request): Promise<Response> {
  return handle(async () => {
    await remove(nameOf(request));
    return json({ ok: true });
  });
}
