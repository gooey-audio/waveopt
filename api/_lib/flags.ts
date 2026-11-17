// Features still in progress, switched on per account: rows in user_flags,
// granted with `node scripts/db.mjs grant <email> <flag>`. The UI reads them
// from /api/me (web/src/server.ts hasFlag). Acoustic field is the exception:
// server-verified account eligibility, with no local or database-grant bypass.
export const FLAGS = {
  /** The enclosure modeller (driver + box, cabinet BEM). */
  enclosure: "enclosure",
  /** Private acoustic field preview; derived from verified identity, not user_flags. */
  acousticField: "acoustic-field",
  /** The /design page (generative styling) and /handles; also hidden server-side by middleware.ts. */
  design: "design",
} as const;
