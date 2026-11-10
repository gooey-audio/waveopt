import "./landing.css";
import { mountAccount } from "./account";
import { FLAGS, hasFlag, probeServer } from "./server";

async function boot() {
  await probeServer();
  mountAccount(document.getElementById("account")!);
  // Enclosure modelling is behind a per-account flag on the hosted build.
  document.getElementById("enclosure-card")!.hidden = !hasFlag(FLAGS.enclosure);
}

boot();
