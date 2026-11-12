// Features still in progress, switched on per account: rows in user_flags,
// granted with `node scripts/db.mjs grant <email> <flag>`. The UI reads them
// from /api/me (web/src/server.ts hasFlag); the local studio has them all.
export const FLAGS = {
  /** The enclosure modeller (driver + box, cabinet BEM). */
  enclosure: "enclosure",
  /** The /design page (generative styling); also hidden server-side by middleware.ts. */
  design: "design",
  /** The ocarina (vessel flute) designer. */
  ocarina: "ocarina",
} as const;
