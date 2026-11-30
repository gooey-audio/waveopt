// Where the solver comes from: the repository, the horn-cli build and the
// source identity that cache keys and cloud images are pinned to.

import { existsSync, statSync } from "node:fs";
import { join, resolve } from "node:path";

/** Repository root (tools/wgsearch/src → ../../..). */
export const REPO = resolve(import.meta.dir, "../../..");

/** Version of the evaluator's result record. Bump to invalidate every cache entry. */
export const RECORD_VERSION = 1;

export function git(args: string[]): string {
  const p = Bun.spawnSync(["git", "-C", REPO, ...args], { stdout: "pipe", stderr: "pipe" });
  if (p.exitCode !== 0) throw new Error(`git ${args.join(" ")}: ${p.stderr.toString().trim()}`);
  return p.stdout.toString().trim();
}

/** Tracked files with uncommitted changes under `paths` (untracked files are ignored). */
export function dirtyFiles(paths: string[] = []): string[] {
  const out = git(["status", "--porcelain", "--untracked-files=no", "--", ...paths]);
  return out ? out.split("\n").map((l) => l.slice(3)) : [];
}

export interface SourceInfo {
  /** HEAD commit. */
  commit: string;
  /** Identity of everything that decides a solve: the `crates/` tree and `Cargo.lock` at HEAD. */
  sourceId: string;
  /** Uncommitted changes under crates/ or Cargo.* (refused unless allowDirty). */
  dirty: string[];
}

/** The solver source identity. A dirty solver tree is refused unless `allowDirty`; then the id says so. */
export function sourceInfo(allowDirty = !!process.env.WGS_ALLOW_DIRTY): SourceInfo {
  const commit = git(["rev-parse", "HEAD"]);
  const tree = git(["rev-parse", "HEAD:crates"]);
  const lock = git(["rev-parse", "HEAD:Cargo.lock"]);
  const dirty = dirtyFiles(["crates", "Cargo.toml", "Cargo.lock"]);
  if (dirty.length && !allowDirty) {
    throw new Error(
      `the solver source has uncommitted changes (${dirty.slice(0, 5).join(", ")}${dirty.length > 5 ? ", …" : ""}); ` +
        "commit them (or set WGS_ALLOW_DIRTY=1) so results are reproducible",
    );
  }
  const sourceId = `${tree.slice(0, 12)}-${lock.slice(0, 8)}${dirty.length ? "+dirty" : ""}`;
  return { commit, sourceId, dirty };
}

/** Path of the local horn-cli: WAVEOPT_HORN_CLI, else target/release/horn-cli. */
export function hornCliPath(): string {
  return process.env.WAVEOPT_HORN_CLI ?? join(REPO, "target", "release", "horn-cli");
}

let built: string | undefined;

/** Build the release horn-cli once per process (a no-op when it is current) and return its path. */
export function ensureHornCli(): string {
  if (process.env.WAVEOPT_HORN_CLI) return process.env.WAVEOPT_HORN_CLI;
  if (built) return built;
  const p = Bun.spawnSync(["cargo", "build", "--release", "--locked", "-p", "horn-cli"], { cwd: REPO, stdout: "pipe", stderr: "pipe" });
  if (p.exitCode !== 0) throw new Error(`cargo build failed:\n${p.stderr.toString().slice(-2000)}`);
  const path = hornCliPath();
  if (!existsSync(path) || !statSync(path).isFile()) throw new Error(`horn-cli not found at ${path}`);
  built = path;
  return path;
}

/** SHA-256 (hex) of a file. */
export async function fileSha256(path: string): Promise<string> {
  const h = new Bun.CryptoHasher("sha256");
  h.update(await Bun.file(path).arrayBuffer());
  return h.digest("hex");
}
