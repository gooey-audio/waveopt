// The accounts database (Neon Postgres over HTTP, `DATABASE_URL` from the
// Vercel Neon integration). Every query lives here, behind named functions,
// so tests can swap this one module for an in-memory store.
// Schema: db/migrations/*.sql, applied with `node scripts/db.mjs migrate`.

import { neon } from "@neondatabase/serverless";

export class DbError extends Error {}

export function configured(): boolean {
  return !!process.env.DATABASE_URL;
}

function sql() {
  const url = process.env.DATABASE_URL;
  if (!url) throw new DbError("no database: connect the Neon integration (DATABASE_URL) to this deployment");
  return neon(url);
}

export interface User {
  id: string;
  email: string;
  name: string | null;
  picture: string | null;
}

export interface SessionUser extends User {
  flags: string[];
}

/** Insert or refresh the account for a Google identity; returns its id. */
export async function upsertGoogleUser(sub: string, email: string, name: string | null, picture: string | null): Promise<string> {
  const rows = await sql().query(
    `INSERT INTO users (google_sub, email, name, picture) VALUES ($1, $2, $3, $4)
     ON CONFLICT (google_sub) DO UPDATE SET email = EXCLUDED.email, name = EXCLUDED.name, picture = EXCLUDED.picture, last_login_at = now()
     RETURNING id`,
    [sub, email, name, picture],
  );
  return rows[0].id as string;
}

export async function createSession(tokenHash: string, userId: string, expiresAt: Date): Promise<void> {
  const db = sql();
  await db.query(`DELETE FROM sessions WHERE user_id = $1 AND expires_at <= now()`, [userId]);
  await db.query(`INSERT INTO sessions (token_hash, user_id, expires_at) VALUES ($1, $2, $3)`, [tokenHash, userId, expiresAt.toISOString()]);
}

/** The signed-in user (and their flags) for a live session, else null. */
export async function sessionUser(tokenHash: string): Promise<SessionUser | null> {
  const rows = await sql().query(
    `SELECT u.id, u.email, u.name, u.picture,
            COALESCE(array_agg(f.flag) FILTER (WHERE f.flag IS NOT NULL), '{}') AS flags
       FROM sessions s JOIN users u ON u.id = s.user_id LEFT JOIN user_flags f ON f.user_id = u.id
      WHERE s.token_hash = $1 AND s.expires_at > now()
      GROUP BY u.id`,
    [tokenHash],
  );
  if (!rows.length) return null;
  const r = rows[0];
  return { id: r.id, email: r.email, name: r.name, picture: r.picture, flags: [...r.flags].sort() };
}

export async function deleteSession(tokenHash: string): Promise<void> {
  await sql().query(`DELETE FROM sessions WHERE token_hash = $1`, [tokenHash]);
}
