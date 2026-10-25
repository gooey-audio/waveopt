import { handle, json, listAll } from "../_lib/designs.js";

export function GET(): Promise<Response> {
  return handle(async () => json(await listAll()));
}
