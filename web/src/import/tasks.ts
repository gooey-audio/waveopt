// The heavy steps of a mesh import, as plain functions of plain data: what
// the worker runs.

import type { BemBody } from "../bem/pipeline";
import type { MeshSurvey } from "../source_marks";
import { bemBody, previewBody, type ImportFields } from "./body";
import type { Mesh } from "./mesh";
import { loadParts, normalize, type Placement } from "./normalize";
import { inspect, normalizeMarked, type Source } from "./sources";

export interface ImportOptions extends Placement {
  units: string;
  /** Marked by hand; null: find the throat. */
  source: Source | null;
  /** Close the other holes with rigid caps. */
  closeOthers: boolean;
  /** Source plane above the rear and throat diameter; null: measure them. */
  throatZ: number | null;
  throatD: number | null;
}

/** An imported part in the studio's frame. */
export interface ImportedPart {
  body: Mesh;
  /** The triangles that move, for a marked source. */
  patch: Mesh | null;
  fields: ImportFields;
}

export interface Tasks {
  inspect(positions: Float32Array, units: string, edgeAngle: number): MeshSurvey;
  import(positions: Float32Array, o: ImportOptions): ImportedPart & { notes: string[] };
  bem(part: ImportedPart, tier: string): BemBody;
  preview(part: ImportedPart): { positions: Float32Array; indices: Uint32Array; tags: Uint8Array };
}

export const tasks: Tasks = {
  inspect,
  import(positions, o) {
    const { mesh, notes } = loadParts(positions, o.units, !!o.source || o.mount === "baffle");
    if (!o.source) {
      const r = normalize(mesh, o);
      return { body: r.mesh, patch: null, fields: r.fields, notes: [...notes, ...r.notes] };
    }
    const r = normalizeMarked(mesh, o.source, o);
    return { body: r.mesh, patch: r.patch, fields: r.fields, notes: [...notes, ...r.notes] };
  },
  bem: (p, tier) => bemBody(p.body, p.patch, p.fields, tier),
  preview: (p) => previewBody(p.body, p.patch, p.fields),
};
