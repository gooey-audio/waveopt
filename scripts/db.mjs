#!/usr/bin/env node
// Operations on the hosted studio's accounts database and Blob store.
// Reads DATABASE_URL and BLOB_READ_WRITE_TOKEN from the environment or from
// .env.local (`vercel env pull .env.local`).
//
//   node scripts/db.mjs migrate                        apply db/migrations/*.sql
//   node scripts/db.mjs users                          list accounts and their flags
//   node scripts/db.mjs grant <email> <flag>           e.g. grant you@example.com enclosure
//   node scripts/db.mjs revoke <email> <flag>
//   node scripts/db.mjs copy-legacy-designs <email>    copy waveopt/designs/*.json into that account
//
// grant, revoke and copy-legacy-designs need the account to exist: sign in once first.

import { Pool } from "@neondatabase/serverless";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const envFile = path.join(ROOT, ".env.local");
if (fs.existsSync(envFile)) {
  // Values already in the environment win over the file.
  const before = { ...process.env };
  process.loadEnvFile(envFile);
  Object.assign(process.env, before);
}

const LEGACY_PREFIX = process.env.WAVEOPT_DESIGNS_PREFIX || "waveopt/designs/";
const USERS_PREFIX = process.env.WAVEOPT_USERS_PREFIX || "waveopt/users/";

function die(msg) {
  console.error(msg);
  process.exit(1);
}

function pool() {
  const url = process.env.DATABASE_URL_UNPOOLED || process.env.DATABASE_URL;
  if (!url) die("DATABASE_URL is not set (run `vercel env pull .env.local`)");
  return new Pool({ connectionString: url });
}

async function migrate(db) {
  await db.query("CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())");
  const done = new Set((await db.query("SELECT name FROM schema_migrations")).rows.map((r) => r.name));
  const dir = path.join(ROOT, "db", "migrations");
  for (const name of fs.readdirSync(dir).filter((f) => f.endsWith(".sql")).sort()) {
    if (done.has(name)) continue;
    const client = await db.connect();
    try {
      await client.query("BEGIN");
      await client.query(fs.readFileSync(path.join(dir, name), "utf8"));
      await client.query("INSERT INTO schema_migrations (name) VALUES ($1)", [name]);
      await client.query("COMMIT");
      console.log(`applied ${name}`);
    } catch (e) {
      await client.query("ROLLBACK");
      throw e;
    } finally {
      client.release();
    }
  }
  console.log("database is up to date");
}

async function userByEmail(db, email) {
  const rows = (await db.query("SELECT id, email FROM users WHERE lower(email) = lower($1)", [email])).rows;
  if (!rows.length) die(`no account for ${email}: sign in to the hosted studio once first`);
  if (rows.length > 1) die(`several accounts share ${email}; use SQL`);
  return rows[0];
}

async function users(db) {
  const rows = (
    await db.query(`SELECT u.email, u.name, u.id, u.last_login_at, COALESCE(string_agg(f.flag, ',' ORDER BY f.flag), '') AS flags
                      FROM users u LEFT JOIN user_flags f ON f.user_id = u.id GROUP BY u.id ORDER BY u.created_at`)
  ).rows;
  console.table(rows);
}

// ---------------------------------------------------------------- Blob (same REST calls as api/_lib/blob.ts)
const API = "https://blob.vercel-storage.com";
function blobAuth() {
  const t = process.env.WAVEOPT_BLOB_TOKEN || process.env.BLOB_READ_WRITE_TOKEN;
  if (!t) die("no Blob token (BLOB_READ_WRITE_TOKEN or WAVEOPT_BLOB_TOKEN)");
  return { t, store: t.split("_")[3].toLowerCase() };
}
const blobUrl = (store, p) => `https://${store}.private.blob.vercel-storage.com/${p.split("/").map(encodeURIComponent).join("/")}`;

async function blobList(prefix) {
  const { t } = blobAuth();
  const out = [];
  let cursor;
  for (;;) {
    const q = new URLSearchParams({ prefix, limit: "1000", ...(cursor ? { cursor } : {}) });
    const r = await fetch(`${API}?${q}`, { headers: { authorization: `Bearer ${t}`, "x-api-version": "12" } });
    if (!r.ok) die(`blob list ${prefix}: HTTP ${r.status}`);
    const d = await r.json();
    out.push(...d.blobs);
    cursor = d.cursor;
    if (!d.hasMore) return out;
  }
}

async function copyLegacy(db, email) {
  const user = await userByEmail(db, email);
  const { t, store } = blobAuth();
  const dest = `${USERS_PREFIX}${user.id}/designs/`;
  const have = new Set((await blobList(dest)).map((b) => b.pathname.slice(dest.length)));
  const legacy = (await blobList(LEGACY_PREFIX)).filter((b) => b.pathname.endsWith(".json") && !b.pathname.slice(LEGACY_PREFIX.length).includes("/"));
  let copied = 0;
  for (const b of legacy) {
    const file = b.pathname.slice(LEGACY_PREFIX.length);
    if (have.has(file)) {
      console.log(`skip   ${file} (already in the account)`);
      continue;
    }
    const g = await fetch(`${blobUrl(store, b.pathname)}?cache=0`, { headers: { authorization: `Bearer ${t}` } });
    if (!g.ok) die(`blob get ${b.pathname}: HTTP ${g.status}`);
    const body = await g.text();
    const p = await fetch(`${API}/?pathname=${encodeURIComponent(dest + file)}`, {
      method: "PUT",
      body,
      headers: {
        authorization: `Bearer ${t}`,
        "x-api-version": "12",
        "x-vercel-blob-access": "private",
        "x-add-random-suffix": "0",
        "x-allow-overwrite": "0",
        "x-content-type": "application/json",
      },
    });
    if (!p.ok) die(`blob put ${dest + file}: HTTP ${p.status} ${(await p.text()).slice(0, 200)}`);
    console.log(`copied ${file}`);
    copied++;
  }
  console.log(`${copied} copied into ${dest} for ${user.email}; the originals in ${LEGACY_PREFIX} are untouched`);
}

const [cmd, ...args] = process.argv.slice(2);
const db = pool();
try {
  switch (cmd) {
    case "migrate":
      await migrate(db);
      break;
    case "users":
      await users(db);
      break;
    case "grant": {
      const [email, flag] = args;
      if (!email || !flag) die("usage: grant <email> <flag>");
      const u = await userByEmail(db, email);
      await db.query("INSERT INTO user_flags (user_id, flag) VALUES ($1, $2) ON CONFLICT DO NOTHING", [u.id, flag]);
      console.log(`${u.email}: +${flag}`);
      break;
    }
    case "revoke": {
      const [email, flag] = args;
      if (!email || !flag) die("usage: revoke <email> <flag>");
      const u = await userByEmail(db, email);
      await db.query("DELETE FROM user_flags WHERE user_id = $1 AND flag = $2", [u.id, flag]);
      console.log(`${u.email}: -${flag}`);
      break;
    }
    case "copy-legacy-designs":
      if (!args[0]) die("usage: copy-legacy-designs <email>");
      await copyLegacy(db, args[0]);
      break;
    default:
      die(fs.readFileSync(fileURLToPath(import.meta.url), "utf8").split("\n").slice(1, 13).map((l) => l.replace(/^\/\/ ?/, "")).join("\n"));
  }
} finally {
  await db.end();
}
