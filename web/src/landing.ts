import "./landing.css";
import { mountAccount } from "./account";
import { FLAGS, hasFlag, probeServer } from "./server";

async function boot() {
  await probeServer();
  mountAccount(document.getElementById("account")!);
  // Enclosure modelling is behind a per-account flag on the hosted build.
  document.getElementById("enclosure-card")!.hidden = !hasFlag(FLAGS.enclosure);
  // So is the Design page (middleware.ts also hides the page itself).
  for (const id of ["design-link", "design-nav"]) document.getElementById(id)!.hidden = !hasFlag(FLAGS.design);
}

boot();
