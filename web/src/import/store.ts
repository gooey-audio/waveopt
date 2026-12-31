// Imported meshes, kept in this browser (IndexedDB). Nothing is uploaded.

import type { ImportFields } from "./body";
import type { ImportedPart, ImportOptions } from "./tasks";

export interface ImportEntry extends ImportFields {
  id: string;
  name: string;
  description: string;
  imported: true;
  created: number;
  notes: string[];
}

interface Stored {
  id: string;
  part: ImportedPart;
  options: ImportOptions;
  file: Blob;
}

let opened: Promise<IDBDatabase> | null = null;

const done = <T>(r: IDBRequest<T>) =>
  new Promise<T>((resolve, reject) => {
    r.onsuccess = () => resolve(r.result);
    r.onerror = () => reject(r.error);
  });

function db(): Promise<IDBDatabase> {
  opened ??= (() => {
    const r = indexedDB.open("waveopt-imports", 1);
    // The list is read often, the meshes one at a time.
    r.onupgradeneeded = () => {
      r.result.createObjectStore("entries", { keyPath: "id" });
      r.result.createObjectStore("parts", { keyPath: "id" });
    };
    return done(r);
  })();
  opened.catch(() => (opened = null));
  return opened;
}

const finished = (t: IDBTransaction) =>
  new Promise<void>((resolve, reject) => {
    t.oncomplete = () => resolve();
    t.onerror = t.onabort = () => reject(t.error?.name === "QuotaExceededError" ? new Error("this browser has no room left for the mesh: delete an import or free disk space") : (t.error ?? new Error("could not store the mesh")));
  });

/** Same file and options, same id. */
export async function importId(positions: Float32Array, options: ImportOptions): Promise<string> {
  const o = new TextEncoder().encode(JSON.stringify(options));
  const all = new Uint8Array(positions.byteLength + o.length);
  all.set(new Uint8Array(positions.buffer, positions.byteOffset, positions.byteLength));
  all.set(o, positions.byteLength);
  // Hashing needs a secure page.
  const hash = crypto.subtle ? new Uint8Array(await crypto.subtle.digest("SHA-256", all)) : crypto.getRandomValues(new Uint8Array(8));
  return `import-${[...hash.slice(0, 8)].map((x) => x.toString(16).padStart(2, "0")).join("")}`;
}

export async function saveImport(entry: ImportEntry, stored: Omit<Stored, "id">): Promise<void> {
  const t = (await db()).transaction(["entries", "parts"], "readwrite");
  t.objectStore("entries").put(entry);
  t.objectStore("parts").put({ ...stored, id: entry.id });
  await finished(t);
}

const here = new Set<string>();
/** Whether this browser has the mesh, as of the last `listImports`. */
export const isImportedHere = (id: unknown): boolean => here.has(id as string);

/** Oldest first. */
export async function listImports(): Promise<ImportEntry[]> {
  const all: ImportEntry[] = await done((await db()).transaction("entries").objectStore("entries").getAll());
  here.clear();
  for (const e of all) here.add(e.id);
  return all.sort((a, b) => a.created - b.created);
}

export async function loadImport(id: string): Promise<ImportedPart | null> {
  const s: Stored | undefined = await done((await db()).transaction("parts").objectStore("parts").get(id));
  return s?.part ?? null;
}

/** False if this browser does not have it. */
export async function deleteImport(id: string): Promise<boolean> {
  const had = !!(await loadImport(id));
  const t = (await db()).transaction(["entries", "parts"], "readwrite");
  t.objectStore("entries").delete(id);
  t.objectStore("parts").delete(id);
  await finished(t);
  return had;
}
