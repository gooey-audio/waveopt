import { listAll } from "../_lib/designs.js";
import { handle, json } from "../_lib/http.js";
import { requireUser } from "../_lib/session.js";

export function GET(request: Request): Promise<Response> {
  return handle(async () => json(await listAll((await requireUser(request)).id)));
}
