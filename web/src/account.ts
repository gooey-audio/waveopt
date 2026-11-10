// The account control in the studio top bar and the landing masthead:
// "Sign in with Google" when signed out, avatar + Sign out when signed in.
// Only on a hosted build with sign-in configured; the local studio has no accounts.

import "./account.css";
import { currentUser, hasFeature, isHosted } from "./server";

const here = () => location.pathname + location.search + location.hash;

/** Start Google sign-in, coming back to `next` (default: this page as it is now). */
export function signIn(next = here()): void {
  location.href = `/api/auth/google?next=${encodeURIComponent(next)}`;
}

export function mountAccount(host: HTMLElement): void {
  host.replaceChildren();
  host.hidden = !(isHosted() && hasFeature("accounts"));
  if (host.hidden) return;
  host.classList.add("account");
  const user = currentUser();
  if (!user) {
    const a = document.createElement("a");
    a.className = "account-signin";
    a.href = "/api/auth/google";
    a.textContent = "Sign in";
    a.title = "Sign in with Google to save designs to your account";
    // The hash holds the current design: come back to it after signing in.
    a.addEventListener("click", () => (a.href = `/api/auth/google?next=${encodeURIComponent(here())}`));
    host.appendChild(a);
    return;
  }
  const who = [user.name, user.email].filter(Boolean).join(" · ");
  const face = document.createElement(user.picture ? "img" : "span");
  face.className = "account-face";
  face.title = `Signed in as ${who}`;
  if (face instanceof HTMLImageElement) {
    face.src = user.picture!;
    face.alt = "";
    face.referrerPolicy = "no-referrer";
  } else {
    face.textContent = (user.name || user.email).trim().charAt(0).toUpperCase();
  }
  const form = document.createElement("form");
  form.method = "post";
  form.action = "/api/auth/logout";
  const next = document.createElement("input");
  next.type = "hidden";
  next.name = "next";
  const out = document.createElement("button");
  out.type = "submit";
  out.textContent = "Sign out";
  out.title = `Sign out ${who}`;
  form.addEventListener("submit", () => (next.value = here()));
  form.append(next, out);
  host.append(face, form);
}
