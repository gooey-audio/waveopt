import "./landing.css";
import { mountAccount } from "./account";
import { FLAGS, hasFlag, probeServer } from "./server";

async function boot() {
  await probeServer();
  mountAccount(document.getElementById("account")!);
  // Enclosure modelling is behind a per-account flag on the hosted build.
  document.getElementById("enclosure-card")!.hidden = !hasFlag(FLAGS.enclosure);
  // So are the Design page and the handle generator (middleware.ts also hides the pages themselves).
  for (const id of ["design-link", "design-nav", "handles-link"]) document.getElementById(id)!.hidden = !hasFlag(FLAGS.design);
}

boot();
