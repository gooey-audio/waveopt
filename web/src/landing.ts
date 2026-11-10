import "./landing.css";
import { mountAccount } from "./account";
import { probeServer } from "./server";

async function boot() {
  await probeServer();
  mountAccount(document.getElementById("account")!);
}

boot();
