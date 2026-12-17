// All geometry is in mm relative to the baffle centre. Positive x is right,
// positive y is up and the front face is z = 0.
export const MAX_DRIVERS = 10;
export const COLORS = ["#67b1ff", "#ff9d68", "#51d2ad", "#c89aff", "#eaca60", "#f484ad", "#66d7e5", "#c1db79", "#abaafe", "#f6b7ac"];
export const SIGNALS = ["mono", "side", "left", "right"] as const;
export const ROUTES = ["Left", "Right", "Mid", "Side"] as const;
export type Signal = typeof SIGNALS[number];
export type Plane = "horizontal" | "vertical";
export interface Guide {
  mouth: number;
  depth: number;
  flare: number;
  tilt: number;
  offset: number;
}
export interface Driver {
  x: number;
  y: number;
  diameter: number;
  guide: Guide | null;
  route: typeof ROUTES[number];
  gain: number;
  delay: number;
  invert: boolean;
  mute: boolean;
  high: number;
  low: number;
}
export interface Design {
  width: number;
  height: number;
  depth: number;
  drivers: Driver[];
}
export interface Setup {
  design: Design;
  frequency: number;
  distance: number;
  edge: number;
  signal: Signal;
  plane: Plane;
}

export function driver(x: number, y: number, diameter: number, route: Driver["route"] = "Mid"): Driver {
  return { x, y, diameter, guide: null, route, gain: 0, delay: 0, invert: false, mute: false, high: 0, low: 0 };
}

export function preset(name: string): Setup {
  const design: Design = { width: 400, height: 220, depth: 140, drivers: [] };
  switch (name) {
    case "single":
      design.drivers = [driver(0, 0, 130)];
      break;
    case "vertical":
      Object.assign(design, { width: 220, height: 400 });
      design.drivers = [driver(0, 122.5, 100, "Left"), driver(0, -122.5, 100, "Right")];
      break;
    case "three":
      design.height = 260;
      design.drivers = [driver(-117, -42, 122, "Left"), driver(117, -42, 122, "Right"), driver(0, 55, 80)];
      break;
    case "four":
      design.drivers = [-144, -48, 48, 144].map(x => driver(x, 0, 74, x < 0 ? "Left" : "Right"));
      break;
    default:
      design.drivers = [driver(-122.5, 0, 100, "Left"), driver(122.5, 0, 100, "Right")];
  }
  return { design, frequency: 1400, distance: 2, edge: 24, signal: "mono", plane: name === "vertical" ? "vertical" : "horizontal" };
}

const inRange = (n: number, min: number, max: number) => Number.isFinite(n) && n >= min && n <= max;
const filterOK = (f: number) => f === 0 || inRange(f, 10, 40000);

// Validate shared links and stored state before they reach controls or Wasm.
export function decodeSetup(raw: string): Setup | null {
  try {
    if (raw.length > 16000) return null;
    const s: Setup = JSON.parse(raw);
    const { width, height, depth, drivers } = s.design;
    if (![width, height, depth].every(x => inRange(x, 40, 2000))
      || !Array.isArray(drivers) || !inRange(drivers.length, 1, MAX_DRIVERS)
      || !inRange(s.frequency, 100, 4000) || !inRange(s.distance, 0.5, 10) || ![20, 24, 32, 44].includes(s.edge)
      || !SIGNALS.includes(s.signal) || !["horizontal", "vertical"].includes(s.plane)) return null;
    for (const d of drivers) {
      if (!inRange(d.diameter, 10, 500) || !inRange(d.x, -1000, 1000) || !inRange(d.y, -1000, 1000)
        || !ROUTES.includes(d.route) || !inRange(d.gain, -60, 12) || !inRange(d.delay, 0, 20)
        || typeof d.invert !== "boolean" || typeof d.mute !== "boolean" || !filterOK(d.high) || !filterOK(d.low)) return null;
      const g = d.guide;
      if (g !== null && (!inRange(g.mouth, 10, 1000) || !inRange(g.depth, 1, 500) || !inRange(g.tilt, -60, 60)
        || !inRange(g.offset, -500, 500) || !inRange(g.flare, 0, 1))) return null;
    }
    return s;
  } catch { return null; }
}

export function aperture(d: Driver) {
  return { x: d.x + (d.guide?.offset ?? 0), y: d.y, radius: (d.guide?.mouth ?? d.diameter) / 2 };
}

export function clearance(design: Design, x: number, y: number, except = -1) {
  let gap = Math.min(design.width / 2 - Math.abs(x), design.height / 2 - Math.abs(y));
  design.drivers.forEach((other, j) => {
    if (j === except) return;
    const o = aperture(other);
    gap = Math.min(gap, Math.hypot(x - o.x, y - o.y) - o.radius);
  });
  return gap;
}

export function problem(s: Setup): string | null {
  const { design } = s;
  for (const [i, d] of design.drivers.entries()) {
    const tag = "D" + (i + 1);
    const g = d.guide;
    if (g) {
      const rise = d.diameter / 2 * Math.abs(Math.sin(g.tilt * Math.PI / 180));
      if (g.mouth <= d.diameter || g.mouth < d.diameter + 2 * Math.abs(g.offset))
        return tag + " needs a larger mouth to contain the piston and offset.";
      if (g.depth <= rise || g.depth + rise >= design.depth)
        return tag + " must fit between the baffle and rear panel. Check depth and tilt.";
    }
    const a = aperture(d);
    if (clearance(design, a.x, a.y, i) <= a.radius + 0.5)
      return tag + " needs over 0.5 mm clearance from other apertures and the baffle edge.";
    if (d.high && d.low && d.high >= d.low) return tag + " high-pass must be below low-pass.";
  }
  if (s.distance * 1000 <= Math.max(design.width, design.height) / 2) return "Move the mic beyond both baffle edges.";
  return null;
}

/** Try the centre first, then search for a gap without moving any existing driver. */
export function addDriver(design: Design, size: number): Driver | null {
  if (design.drivers.length >= MAX_DRIVERS) return null;
  let best = { x: 0, y: 0, radius: clearance(design, 0, 0) - 1 };
  if (best.radius < size / 2) {
    for (let i = -24; i <= 24; i++) for (let j = -24; j <= 24; j++) {
      const x = Math.round(design.width * i / 50), y = Math.round(design.height * j / 50);
      const radius = clearance(design, x, y) - 1;
      if (radius > best.radius) best = { x, y, radius };
    }
  }
  if (best.radius < 5) return null;
  return driver(best.x, best.y, Math.min(size, Math.floor(2 * best.radius)));
}

export function meshInput({ design, edge }: Setup) {
  return {
    size_mm: [design.width, design.height, design.depth],
    edge_mm: edge,
    drivers: design.drivers.map(d => ({
      piston: { x_mm: d.x, y_mm: d.y, radius_mm: d.diameter / 2 },
      guide: d.guide && {
        depth_mm: d.guide.depth, mouth_radius_mm: d.guide.mouth / 2,
        offset_mm: d.guide.offset, splay_deg: d.guide.tilt, flare: d.guide.flare,
      },
    })),
  };
}

// Both planes and all source transfers are captured together. Mix edits only
// recombine them. Changes to the sound field always require a different key.
export const fieldKey = (s: Setup) => JSON.stringify([meshInput(s), s.frequency, s.distance]);
