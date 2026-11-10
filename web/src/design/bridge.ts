// Style genome ↔ enclosure design (the studio's Enclosure mode).
//
// The enclosure model knows a rounded box, 1–4 woofers on the baffle and a
// port or passive radiator. Going to the studio, the genome's outside size,
// woofers and port become those; tweeters, waveguides, feet and finishes
// are not modelled, and a non-box form is entered as its bounding box with
// `box.displacement` raised so the net volume matches the form. The genome
// rides along in the design's opaque `style` field and comes back intact.

import { ACOUSTIC_LOCK, hashSeed, isFlatFront, nameFor, type PortKind, type StyleGenome } from "./genome";
import { defaults } from "./catalog";
import { repair } from "./sample";
import { bodyBounds, innerVolumeL, layout } from "./shape";

export interface Presets {
  boxes: any[];
  drivers: { name: string; driver: any }[];
  radiators: { name: string; pr: any }[];
}

/** Effective cone diameter (mm) from Sd (cm²), and back. A frame is about 1/0.78 of the cone. */
const coneDia = (sd: number) => 2 * Math.sqrt((sd * 100) / Math.PI);
export const frameFromSd = (sd: number) => Math.round(coneDia(sd) / 0.78 / 5) * 5;
export const sdFromFrame = (d: number) => (Math.PI * (0.39 * d) ** 2) / 100;

const without = <T extends object>(o: T, k: string): T => {
  const c: any = { ...o };
  delete c[k];
  return c;
};

function portKindOf(d: any): PortKind {
  const box = d.box ?? {};
  if (box.type === "closed" || box.type === "infinite_baffle") return "none";
  if (box.type === "passive_radiator") return "side_pr";
  const port = box.port ?? {};
  if (port.position === "rear") return "rear";
  return port.shape?.kind === "rect" ? "slot_front" : "round_front";
}

/** A genome for an enclosure: its own `style` if it has one, refreshed from the cabinet, with the acoustic genes locked. */
export function fromEnclosure(d: any): StyleGenome {
  const cab = d.cabinet ?? {};
  const styled = d.style && d.style.v === 1;
  const g: StyleGenome = styled ? structuredClone(d.style) : defaults(hashSeed(Math.round(cab.width ?? 0), Math.round(cab.height ?? 0)));
  if (!styled) {
    g.name = d.name ? `${d.name} (styled)` : nameFor(g.seed);
    g.form.archetype = (cab.edge_radius ?? 0) > 6 ? "rounded" : "box";
    g.form.edge = (cab.edge_radius ?? 0) > 3 ? "radius" : "sharp";
    g.form.edge_size = cab.edge_radius ?? 12;
  }
  if (styled) {
    // The cabinet is the form's bounding box: scale the form by however much the studio changed it.
    const bb = bodyBounds(g);
    const k = (v: number | undefined, was: number) => (v && Math.abs(v - Math.round(was)) > 1 ? v / was : 1);
    g.form.width = Math.round(g.form.width * k(cab.width, bb.width));
    g.form.height = Math.round(g.form.height * k(cab.height, bb.height));
    g.form.depth = Math.round(g.form.depth * k(cab.depth, bb.depth));
  } else {
    g.form.width = cab.width ?? g.form.width;
    g.form.height = cab.height ?? g.form.height;
    g.form.depth = cab.depth ?? g.form.depth;
  }
  const slots: any[] = d.drivers?.length ? d.drivers : [{ driver: d.driver, x: cab.driver_x ?? 0, y: cab.driver_y ?? 0 }];
  g.layout.pinned = slots.map((s) => ({ x: s.x ?? 0, y: (s.y ?? 0) + g.form.height / 2, d: frameFromSd(s.driver?.sd ?? 125) }));
  g.layout.woofer_d = g.layout.pinned[0].d;
  g.layout.woofer_count = slots.length;
  if (!styled) {
    const sameRow = slots.length > 1 && slots.every((s) => Math.abs((s.y ?? 0) - (slots[0].y ?? 0)) < 1);
    g.layout.arrangement = sameRow ? "horizontal" : "tm";
  }
  g.port.kind = portKindOf(d);
  const port = d.box?.port;
  if (port?.shape?.kind === "round") g.port.size = port.shape.diameter;
  else if (port?.shape?.kind === "rect") g.port.size = Math.round(port.shape.height / 0.35);
  g.port.count = port?.count ?? 1;
  g.locks = [...new Set([...(g.locks ?? []), ...ACOUSTIC_LOCK])];
  g.origin = { kind: "enclosure", design: without(d, "style") };
  return repair(g);
}

export interface ToEnclosure {
  design: any;
  notes: string[];
}

/** The built-in driver closest in size to `frame`, among those whose frame fits `maxFrame`. */
function nearestDriver(p: Presets, frame: number, maxFrame = Infinity): any {
  const sd = sdFromFrame(Math.min(frame, maxFrame));
  const fits = p.drivers.filter((d) => frameFromSd(d.driver.sd) <= maxFrame);
  const pool = fits.length ? fits : [...p.drivers].sort((a, b) => a.driver.sd - b.driver.sd).slice(0, 1);
  let best = pool[0];
  for (const d of pool) if (Math.abs(d.driver.sd - sd) < Math.abs(best.driver.sd - sd)) best = d;
  return structuredClone(best.driver);
}

/**
 * The enclosure the studio should model for this genome. `sync` is the wasm
 * `enclosure_sync_json` round trip and `validate` its `lem_validate_json`;
 * when the design doesn't validate (a radiator or port that won't fit the
 * cabinet), simpler port arrangements are tried and the change is noted.
 */
export function toEnclosure(g: StyleGenome, p: Presets, sync?: (d: any) => any, validate?: (d: any) => string[]): ToEnclosure {
  const first = mapGenome(g, p, sync, "column");
  if (!validate) return first;
  const errs = validate(first.design);
  if (!errs.length) return first;
  const ports: PortKind[] = [...new Set<PortKind>([g.port.kind, "rear", "none"])];
  for (const woofers of ["column", "row", "one"] as WooferMode[])
    for (const kind of ports) {
      if (woofers === "column" && kind === g.port.kind) continue;
      const alt = mapGenome({ ...structuredClone(g), port: { ...g.port, kind } }, p, sync, woofers);
      if (validate(alt.design).length) continue;
      alt.design.style = without(g, "origin");
      const how = [kind !== g.port.kind && (kind === "none" ? "a sealed box" : "a rear port"), woofers === "row" && "the extra woofers side by side", woofers === "one" && "one woofer"].filter(Boolean).join(" and ");
      alt.notes.unshift(`${errs[0]} — modelled with ${how} instead`);
      return alt;
    }
  first.notes.unshift(`the studio will flag: ${errs.join("; ")}`);
  return first;
}

/** Where woofers that aren't on the front go on the modelled baffle. */
type WooferMode = "column" | "row" | "one";

function mapGenome(g: StyleGenome, p: Presets, sync: ((d: any) => any) | undefined, mode: WooferMode): ToEnclosure {
  const notes: string[] = [];
  const origin = g.origin?.design;
  const kind = g.port.kind;
  const type = kind === "none" ? "closed" : kind === "side_pr" ? "passive_radiator" : "vented";
  const presetFor = (t: string) => p.boxes.find((b) => b.box?.type === t && (t !== "vented" || (b.drivers?.length ?? 1) === 1)) ?? p.boxes[0];
  const d: any = structuredClone(origin && origin.box?.type === type ? origin : presetFor(type));
  if (origin && origin.box?.type !== type) {
    // Keep the drivers and the simulation settings; take the box from a preset of the new type.
    d.drivers = structuredClone(origin.drivers);
    d.sim = structuredClone(origin.sim);
    d.wiring = origin.wiring;
    notes.push(`box type changed to ${type.replace("_", " ")} (from a built-in preset)`);
  }
  d.kind = "enclosure";
  d.name = g.name;

  const bb = bodyBounds(g);
  const cab = d.cabinet;
  cab.source = "parametric";
  cab.width = Math.round(bb.width);
  cab.height = Math.round(bb.height);
  cab.depth = Math.round(bb.depth);
  const minSide = Math.min(cab.width, cab.height, cab.depth);
  const edge = !isFlatFront(g) ? 0.3 * minSide : g.form.edge === "sharp" ? 2 : g.form.edge === "chamfer" ? g.form.edge_size * 0.6 : g.form.edge_size;
  cab.edge_radius = Math.round(Math.min(edge, 0.45 * minSide));

  // Woofers: positions from the layout, drivers from the origin when the count matches.
  const L = layout(g);
  const all = L.slots.filter((s) => s.role === "woofer" || s.role === "coax");
  const woofers = (mode === "one" ? [all.find((s) => s.face === "front") ?? all[0]] : all).slice(0, 4);
  if (all.length > 4) notes.push("only the first 4 woofers are modelled");
  if (woofers.some((s) => s.face !== "front")) notes.push("side and down-firing woofers are modelled on the baffle");
  const keep = origin && origin.drivers?.length === woofers.length;
  const tmpl = d.drivers?.[0] ?? { polarity: "normal", filter: { kind: "none" }, displacement_l: null };
  // Side and down-firing woofers go on the baffle, in a column under the front drivers.
  let below = Math.min(g.form.height * 0.6, ...L.slots.filter((s) => s.face === "front").map((s) => s.y - s.h / 2));
  const off = woofers.filter((s) => s.face !== "front");
  const rowW = off.reduce((a, s) => a + s.d + 8, -8);
  let rowX = -rowW / 2;
  const at = woofers.map((s) => {
    if (s.face === "front") return { x: s.x, y: s.y };
    if (mode === "row") {
      const x = rowX + s.d / 2;
      rowX += s.d + 8;
      return { x, y: below - 8 - Math.max(...off.map((o) => o.d)) / 2 };
    }
    const y = below - 8 - s.d / 2;
    below = y - s.d / 2;
    return { x: 0, y };
  });
  d.drivers = woofers.map((s, i) => ({
    ...structuredClone(keep ? origin.drivers[i] : tmpl),
    driver: keep ? structuredClone(origin.drivers[i].driver) : nearestDriver(p, s.d, cab.width - 2 * (cab.wall ?? 18) - 4),
    x: Math.round(at[i].x),
    y: Math.round(at[i].y - cab.height / 2),
  }));
  if (!keep) notes.push("woofers matched to the nearest built-in driver by size");
  d.driver = structuredClone(d.drivers[0].driver);
  cab.driver_x = d.drivers[0].x;
  cab.driver_y = d.drivers[0].y;
  if (d.drivers.length > 1 && d.wiring === "series") d.drivers.forEach((s: any) => (s.filter = { kind: "none" }));

  // Port.
  if (type === "vented") {
    const port = d.box.port;
    const spot = L.ports[0];
    port.count = kind === "slot_front" || kind === "side_slots" ? 1 : Math.max(1, Math.round(g.port.count));
    port.shape = kind === "slot_front" && spot ? { kind: "rect", width: Math.round(Math.min(spot.w, cab.width - 2 * (cab.wall ?? 18) - 10)), height: Math.round(spot.h) } : kind === "side_slots" ? { kind: "rect", width: Math.round(g.port.size * 0.25 * 2), height: 60 } : { kind: "round", diameter: Math.round(g.port.size) };
    port.position = kind === "rear" || kind === "plinth" || kind === "side_slots" ? "rear" : "front";
    if (kind === "trumpet") port.ends = "both_flanged";
    if (kind === "plinth" || kind === "side_slots") notes.push(`${kind === "plinth" ? "down-firing" : "side"} port modelled as a rear port`);
    cab.port_x = 0;
    cab.port_y = Math.round((spot && spot.face === "front" ? spot.y : g.form.height * 0.25) - cab.height / 2);
  } else if (type === "passive_radiator") {
    notes.push("side passive radiator modelled on the baffle row");
    if (!d.box.pr?.sp && p.radiators[0]) d.box.pr = structuredClone(p.radiators[0].pr);
  }

  // A non-box form: the box of its bounding size, less the volume the form doesn't enclose.
  const wall = cab.wall ?? 18;
  const shapeV = innerVolumeL(g, wall);
  const boxV = ((cab.width - 2 * wall) * (cab.height - 2 * wall) * (cab.depth - 2 * wall)) / 1e6;
  const extra = Math.max(0, boxV - shapeV);
  if (extra > 0.05 * boxV) {
    d.box.displacement = Math.round(((origin?.box?.displacement ?? 0) + extra) * 100) / 100;
    notes.push(`studio models a box of equal volume: ${shapeV.toFixed(1)} L inside the form, ${boxV.toFixed(1)} L in its bounding box`);
  } else if (origin) d.box.displacement = origin.box?.displacement ?? d.box.displacement;
  if (g.waveguide.mount !== "none" || L.slots.some((s) => s.role === "tweeter")) notes.push("tweeter and waveguide are not part of the lumped model");

  d.style = without(g, "origin");
  return { design: sync ? sync(d) : d, notes };
}

/** True when a decoded JSON object looks like an enclosure design. */
export function isEnclosure(d: any): boolean {
  return d && typeof d === "object" && d.kind === "enclosure" && d.cabinet;
}
