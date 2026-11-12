// The signed-in user and their feature flags, for the UI. Signed out (or
// sign-in not configured) answers `{user: null, flags: []}`.
import { acousticFieldFlags } from "./_lib/acoustic-field.js";
import { handle, json } from "./_lib/http.js";
import { authConfigured, currentUser } from "./_lib/session.js";

export function GET(request: Request): Promise<Response> {
  return handle(async () => {
    const user = authConfigured() ? await currentUser(request) : null;
    return json({
      user: user && { email: user.email, name: user.name, picture: user.picture },
      flags: acousticFieldFlags(user),
    });
  });
}
