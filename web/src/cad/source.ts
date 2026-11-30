// Literal-preserving edits of a CAD part script.
//
// The script is parsed with a real JavaScript parser (acorn). Editing a parameter rewrites
// just the source range of its literal in `export const defaultParams = {...}`, so comments,
// formatting, extra features and anything else a person wrote survive, and a no-op round
// trip gives back the same bytes. A value that is computed in the source (`depth: 40 + 6`)
// is reported as source-controlled and never overwritten.

import { parse, tokenizer, type Node } from "acorn";

export type Value = number | boolean | string;

export interface ScriptError {
  message: string;
  line: number | null;
  column: number | null;
}

export interface Literal {
  start: number;
  end: number;
  value: Value;
}

export interface ParsedParams {
  /** Every literal default, by name. */
  literals: Record<string, Literal>;
  /** Names whose default is an expression rather than a literal. */
  sourceControlled: string[];
  /** Range of the defaultParams object, for messages. */
  range: [number, number];
}

export class SourceError extends Error {
  constructor(public detail: ScriptError) {
    super(detail.line ? `line ${detail.line}:${detail.column}: ${detail.message}` : detail.message);
  }
}

const OPTS = { ecmaVersion: "latest", sourceType: "module", locations: true } as const;

/** Parse a module, or throw a SourceError with the location of the syntax error. */
export function parseModule(src: string): any {
  try {
    return parse(src, OPTS);
  } catch (e: any) {
    const loc = e?.loc as { line: number; column: number } | undefined;
    throw new SourceError({ message: String(e?.message ?? e).replace(/\s*\(\d+:\d+\)$/, ""), line: loc?.line ?? null, column: loc ? loc.column + 1 : null });
  }
}

/** `export const <name> = <init>`: the declaration statement and its initializer. */
function exportedConst(ast: any, name: string): { stmt: any; init: any } | null {
  for (const stmt of ast.body) {
    if (stmt.type !== "ExportNamedDeclaration" || stmt.declaration?.type !== "VariableDeclaration") continue;
    for (const decl of stmt.declaration.declarations) {
      if (decl.id?.type === "Identifier" && decl.id.name === name) return { stmt, init: decl.init };
    }
  }
  return null;
}

function keyName(prop: any): string | null {
  if (prop.type !== "Property" || prop.computed || prop.kind !== "init") return null;
  if (prop.key.type === "Identifier") return prop.key.name;
  if (prop.key.type === "Literal" && typeof prop.key.value === "string") return prop.key.value;
  return null;
}

/** A plain literal value node (number, boolean, string, or a negated number). */
function literalOf(node: any): Value | undefined {
  if (node.type === "Literal" && (typeof node.value === "number" || typeof node.value === "boolean" || typeof node.value === "string")) return node.value;
  if (node.type === "UnaryExpression" && node.operator === "-" && node.argument.type === "Literal" && typeof node.argument.value === "number") return -node.argument.value;
  return undefined;
}

/** The literal defaults of `export const defaultParams = {...}`. */
export function readParams(src: string, ast = parseModule(src)): ParsedParams {
  const found = exportedConst(ast, "defaultParams");
  if (!found || found.init?.type !== "ObjectExpression") {
    throw new SourceError({ message: "no `export const defaultParams = { ... }` object literal", line: found ? found.stmt.loc.start.line : null, column: null });
  }
  const literals: Record<string, Literal> = {};
  const sourceControlled: string[] = [];
  for (const prop of found.init.properties) {
    const name = keyName(prop);
    if (name === null) continue;
    const v = literalOf(prop.value);
    if (v === undefined) sourceControlled.push(name);
    else literals[name] = { start: prop.value.start, end: prop.value.end, value: v };
  }
  return { literals, sourceControlled, range: [found.init.start, found.init.end] };
}

/** Plain values of the literal defaults. */
export function paramValues(p: ParsedParams): Record<string, Value> {
  return Object.fromEntries(Object.entries(p.literals).map(([k, l]) => [k, l.value]));
}

/** Source text for a literal value. */
export function formatValue(v: Value): string {
  if (typeof v === "number") return String(+v.toPrecision(12));
  return JSON.stringify(v);
}

export interface WriteResult {
  source: string;
  /** Names that could not be written: missing, or source-controlled. */
  skipped: string[];
}

/** Rewrite the given parameter literals in place; values equal to the current literal keep their bytes. */
export function writeParams(src: string, edits: Record<string, Value>): WriteResult {
  const p = readParams(src);
  const repl: { start: number; end: number; text: string }[] = [];
  const skipped: string[] = [];
  for (const [name, v] of Object.entries(edits)) {
    const lit = p.literals[name];
    if (!lit) {
      skipped.push(name);
      continue;
    }
    if (lit.value === v || (typeof v === "number" && typeof lit.value === "number" && Math.abs(v - lit.value) < 1e-12)) continue;
    repl.push({ start: lit.start, end: lit.end, text: formatValue(v) });
  }
  repl.sort((a, b) => b.start - a.start);
  let out = src;
  for (const r of repl) out = out.slice(0, r.start) + r.text + out.slice(r.end);
  return { source: out, skipped };
}

// ------------------------------------------------------------------ design snapshot

export const SNAPSHOT_FORMAT = "waveopt-cad/v1";
export interface Snapshot {
  format: string;
  template: string;
  version: number;
  design: Record<string, any>;
}

/** A constant expression (JSON-like literal) as a value; anything else throws. */
function evalLiteral(node: any): any {
  switch (node.type) {
    case "Literal":
      return node.value;
    case "UnaryExpression":
      if (node.operator === "-") return -evalLiteral(node.argument);
      if (node.operator === "+") return +evalLiteral(node.argument);
      break;
    case "ArrayExpression":
      return node.elements.map((e: any) => (e === null ? null : evalLiteral(e)));
    case "ObjectExpression": {
      const o: Record<string, any> = {};
      for (const p of node.properties) {
        const k = keyName(p);
        if (k === null) throw new Error("snapshot: unsupported property");
        o[k] = evalLiteral(p.value);
      }
      return o;
    }
    case "Identifier":
      if (node.name === "undefined") return undefined;
      break;
  }
  throw new Error(`snapshot: ${node.type} is not plain data`);
}

/** The embedded `export const waveopt = {...}` design snapshot, or null when absent or not plain data. */
export function readSnapshot(src: string, ast = parseModule(src)): Snapshot | null {
  const found = exportedConst(ast, "waveopt");
  if (!found?.init) return null;
  try {
    const v = evalLiteral(found.init);
    if (v && typeof v === "object" && v.format === SNAPSHOT_FORMAT && v.design && typeof v.design === "object") return v as Snapshot;
  } catch {
    /* not inert data: ignore */
  }
  return null;
}

const SNAPSHOT_HEADER = [
  "",
  "// WaveOpt Studio design snapshot: inert data (the parametric design this part came from).",
  "// WaveOpt reads it back when the file is reopened there; the CAD build does not use it.",
].join("\n");

/** Replace (or append) the snapshot, leaving every other byte as it was. */
export function writeSnapshot(src: string, snap: Snapshot): string {
  const ast = parseModule(src);
  const text = JSON.stringify(snap, null, 2);
  const found = exportedConst(ast, "waveopt");
  if (found?.init) return src.slice(0, found.init.start) + text + src.slice(found.init.end);
  const sep = src.endsWith("\n") ? "" : "\n";
  return `${src}${sep}${SNAPSHOT_HEADER}\nexport const waveopt = ${text};\n`;
}

// ------------------------------------------------------------------ provenance

/**
 * The executable structure of a script: its token stream with every defaultParams literal
 * replaced by a placeholder and the snapshot declaration left out. Comments and layout do
 * not count. Two scripts with the same key build the same geometry for the same parameters.
 */
export function structureKey(src: string): string {
  const ast = parseModule(src);
  const p = readParams(src, ast);
  const holes = Object.values(p.literals).map((l) => [l.start, l.end] as const);
  const snap = exportedConst(ast, "waveopt")?.stmt as Node | undefined;
  const parts: string[] = [];
  for (const t of tokenizer(src, OPTS)) {
    if (snap && t.start >= snap.start && t.end <= snap.end) continue;
    if (holes.some(([s, e]) => t.start >= s && t.end <= e)) {
      // A negated literal is two tokens: one placeholder per literal.
      if (holes.some(([s]) => t.start === s)) parts.push("<P>");
      continue;
    }
    parts.push(`${t.type.label}:${(t as { value?: unknown }).value ?? ""}`);
  }
  return parts.join(" ");
}
