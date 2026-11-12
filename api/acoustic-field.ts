import { handle, json } from "./_lib/http.js";
import { authConfigured, currentUser } from "./_lib/session.js";
import { canUseAcousticField } from "./_lib/acoustic-field.js";

/** Recheck the private preview entitlement before a browser preparation sweep. */
export function GET(request: Request): Promise<Response> {
  return handle(async () => {
    const user = authConfigured() ? await currentUser(request) : null;
    return canUseAcousticField(user) ? json({ allowed: true }) : json({ detail: "Not found" }, 404);
  });
}
