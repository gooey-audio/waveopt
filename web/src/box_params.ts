// Parameter schema for enclosure designs: driver, box, port / passive
// radiator, cabinet and simulation conditions (catalogue units).

import type { LemResponse } from "./lem";
import type { Design, Group } from "./params";

export interface DriverPreset {
  name: string;
  source: string;
  sensitivity_db: number;
  driver: Design;
}

export interface RadiatorPreset {
  name: string;
  source: string;
  pr: Design;
}

const isType = (...t: string[]) => (d: Design) => t.includes(d.box?.type);
const isVented = isType("vented");
const isPr = isType("passive_radiator");
const hasBox = (d: Design) => d.box?.type !== "infinite_baffle";
/** Driver slots of a design (`drivers` is the source of truth); a design
 * saved before driver slots has one, built from the legacy `driver` and
 * `cabinet.driver_x/y`. */
export function slots(d: Design): Design[] {
  if (Array.isArray(d.drivers) && d.drivers.length) return d.drivers;
  return [{ driver: d.driver, x: d.cabinet?.driver_x ?? 0, y: d.cabinet?.driver_y ?? 0 }];
}

/** Driver of slot 0, the one the panel edits (the legacy `driver` is its mirror). */
export const slot0Driver = (d: Design): Design | undefined => slots(d)[0]?.driver;

/** Centre (mm) and Sd (cm²) of every slot: the part of the drivers the BEM
 * radiation load and the cabinet mesh depend on. */
export const slotKey = (d: Design): [number, number, number | undefined][] => slots(d).map((s) => [s.x ?? 0, s.y ?? 0, s.driver?.sd]);
const lumped = (d: Design) => !!slot0Driver(d)?.use_lumped;
const ts = (d: Design) => !slot0Driver(d)?.use_lumped;
const portRound = (d: Design) => (d.box?.port?.shape?.kind ?? "round") === "round";
const parametric = (d: Design) => d.cabinet?.source !== "upload";
const prMech = (d: Design) => d.box?.pr?.mmp != null || d.box?.pr?.fp == null;

/** Port length ↔ tuning, from the wasm model (see `EnclosureDesign::sync`). */
export interface Tuning {
  /** Helmholtz tuning of a vented box (Hz). */
  fb: (d: Design) => number | null;
  /** Port length (mm) that tunes the box to `fb`; null when impossible. */
  lengthFor: (d: Design, fb: number) => number | null;
}

export function boxGroups(drivers: DriverPreset[], radiators: RadiatorPreset[], lem: () => LemResponse | null, tuning: Tuning): Group[] {
  return [
    {
      id: "driver",
      title: "Driver",
      hint: "Thiele/Small",
      open: true,
      fields: [
        {
          kind: "select",
          path: "drivers.0.driver.preset",
          label: "Model",
          options: [["", "Custom"], ...drivers.map((p) => [p.name, p.name] as [string, string])],
          hint: "Load a driver from its datasheet values. Editing any parameter keeps the values but marks the driver as custom.",
          get: (d) => slot0Driver(d)?.preset ?? "",
          set: (d, v) => {
            const p = drivers.find((x) => x.name === v);
            if (p) d.drivers[0].driver = structuredClone(p.driver);
            else d.drivers[0].driver.preset = null;
          },
        },
        {
          kind: "toggle",
          path: "drivers.0.driver.use_lumped",
          label: "Lumped parameters",
          hint: "Edit Bl, Mms, Cms and Rms (Boundary Lab style) instead of Fs, Qms, Qes and Vas. The current driver is converted, so nothing changes until you edit.",
          set: (d, v) => {
            const r = lem();
            const drv = d.drivers[0].driver;
            if (r) {
              const s = r.driver_si;
              if (v) Object.assign(drv, { bl: +s.bl.toFixed(3), mms: +(s.mms * 1e3).toFixed(3), cms: +(s.cms * 1e3).toFixed(4), rms: +s.rms.toFixed(4), mmd: null, fs: null, qms: null, qes: null, vas: null });
              else Object.assign(drv, { fs: +s.fs.toFixed(3), qms: +s.qms.toFixed(4), qes: +s.qes.toFixed(4), vas: +(s.vas * 1e3).toFixed(3), bl: null, mms: null, mmd: null, cms: null, rms: null });
            }
            drv.use_lumped = v;
          },
        },
        { kind: "range", path: "drivers.0.driver.re", label: "Re", min: 1, max: 16, step: 0.01, unit: "Ω", hint: "DC resistance of the voice coil." },
        { kind: "range", path: "drivers.0.driver.le", label: "Le", min: 0, max: 5, step: 0.01, unit: "mH", hint: "Voice-coil inductance. Rolls off the top end and lifts the impedance with frequency." },
        { kind: "range", path: "drivers.0.driver.fs", label: "Fs", min: 10, max: 300, step: 0.1, unit: "Hz", log: true, hint: "Free-air resonance.", when: ts },
        { kind: "range", path: "drivers.0.driver.qms", label: "Qms", min: 0.5, max: 20, step: 0.01, log: true, hint: "Mechanical Q (suspension losses).", when: ts },
        { kind: "range", path: "drivers.0.driver.qes", label: "Qes", min: 0.1, max: 3, step: 0.001, log: true, hint: "Electrical Q (motor damping). Qts = QesQms/(Qes+Qms) sets the box type: < 0.4 vented, 0.4–0.7 closed.", when: ts },
        { kind: "range", path: "drivers.0.driver.vas", label: "Vas", min: 0.5, max: 600, step: 0.1, unit: "L", fixedUnit: true, log: true, hint: "Equivalent air volume of the suspension compliance.", when: ts },
        { kind: "range", path: "drivers.0.driver.bl", label: "Bl", min: 1, max: 40, step: 0.01, unit: "T·m", log: true, hint: "Force factor of the motor.", when: lumped },
        { kind: "range", path: "drivers.0.driver.mms", label: "Mms", min: 1, max: 600, step: 0.1, unit: "g", log: true, hint: "Moving mass including the air load.", when: lumped },
        { kind: "range", path: "drivers.0.driver.cms", label: "Cms", min: 0.02, max: 5, step: 0.001, unit: "mm/N", log: true, hint: "Suspension compliance.", when: lumped },
        { kind: "range", path: "drivers.0.driver.rms", label: "Rms", min: 0.05, max: 30, step: 0.01, unit: "kg/s", log: true, hint: "Mechanical resistance of the suspension.", when: lumped },
        { kind: "range", path: "drivers.0.driver.sd", label: "Sd", min: 10, max: 2000, step: 0.1, unit: "cm²", fixedUnit: true, log: true, hint: "Effective piston area." },
        { kind: "range", path: "drivers.0.driver.xmax", label: "Xmax", min: 0.5, max: 30, step: 0.05, unit: "mm", fixedUnit: true, hint: "Linear excursion, one way. Limits max SPL at low frequencies." },
        { kind: "range", path: "drivers.0.driver.pe", label: "Pe", min: 5, max: 2000, step: 1, unit: "W", log: true, hint: "Thermal power rating. Limits max SPL where excursion does not." },
      ],
    },
    {
      id: "box",
      title: "Box",
      hint: "alignment",
      open: true,
      fields: [
        {
          kind: "select",
          path: "box.type",
          label: "Type",
          options: [["closed", "Closed (sealed)"], ["vented", "Vented (bass reflex)"], ["passive_radiator", "Passive radiator"], ["infinite_baffle", "Infinite baffle"]],
          hint: "Closed: 12 dB/oct roll-off, best transients. Vented and passive radiator: deeper bass, 24 dB/oct below tuning. Infinite baffle: the driver's own free-air response.",
          set: (d, v) => {
            d.box.type = v;
            if (v === "vented" && d.box.fb == null && d.box.port?.length == null) d.box.fb = 40;
          },
        },
        { kind: "readout", path: "box.vb", label: "Net volume", unit: "L", hint: "Net internal air volume: the cabinet inside the walls, less the port tubes and the displacement below. Change the cabinet size or wall to change it.", when: hasBox },
        { kind: "range", path: "box.displacement", label: "Displacement", min: 0, max: 50, step: 0.1, unit: "L", hint: "Volume taken by the driver, bracing and anything else inside the box; subtracted from the net volume.", when: hasBox },
        { kind: "select", path: "box.fill", label: "Filling", options: [["none", "None"], ["light", "Light (+8%)"], ["heavy", "Heavy (+18%)"]], hint: "Fibrous damping makes the box behave larger (isothermal) and lowers Qa.", when: hasBox },
        { kind: "range", path: "box.qa", label: "Qa (absorption)", min: 1, max: 200, step: 0.5, log: true, hint: "Absorption loss Q. 100 = empty box, 5–20 = heavily filled.", when: hasBox },
        { kind: "range", path: "box.ql", label: "Ql (leakage)", min: 0, max: 30, step: 0.1, hint: "Leakage loss Q; 0 turns leakage off. Typical vented boxes measure 5–10.", when: hasBox },
        {
          kind: "range",
          path: "box.fb",
          label: "Fb",
          min: 10,
          max: 200,
          step: 0.1,
          unit: "Hz",
          log: true,
          digits: 2,
          hint: "Box tuning frequency (Helmholtz resonance of box + port). Follows the port size, port length and box volume; setting it changes the port length.",
          when: isVented,
          get: (d) => tuning.fb(d),
          set: (d, v) => {
            const l = tuning.lengthFor(d, v);
            if (l != null) d.box.port.length = Math.max(1, l);
          },
        },
        { kind: "range", path: "box.qp", label: "Qp (port loss)", min: 5, max: 200, step: 1, log: true, hint: "Port loss Q.", when: isVented },
      ],
    },
    {
      id: "port",
      title: "Port",
      hint: "vent",
      open: true,
      when: isVented,
      fields: [
        { kind: "range", path: "box.port.count", label: "Count", min: 1, max: 6, step: 1, int: true, hint: "Number of identical ports." },
        {
          kind: "select",
          path: "box.port.shape.kind",
          label: "Shape",
          options: [["round", "Round"], ["rect", "Slot"]],
          hint: "Round tube or rectangular slot.",
          set: (d, v) => {
            d.box.port.shape = v === "rect" ? { kind: "rect", width: 120, height: 30 } : { kind: "round", diameter: 50 };
          },
        },
        { kind: "range", path: "box.port.shape.diameter", label: "Diameter", min: 10, max: 250, step: 0.5, unit: "mm", hint: "Inner diameter. Bigger ports move air slower (less chuffing) but need more length.", when: portRound },
        { kind: "range", path: "box.port.shape.width", label: "Width", min: 10, max: 600, step: 1, unit: "mm", hint: "Slot width.", when: (d) => !portRound(d) },
        { kind: "range", path: "box.port.shape.height", label: "Height", min: 5, max: 200, step: 1, unit: "mm", hint: "Slot height.", when: (d) => !portRound(d) },
        { kind: "range", path: "box.port.length", label: "Length", min: 5, max: 1500, step: 1, unit: "mm", log: true, digits: 1, hint: "Physical port length. Longer or narrower ports tune the box lower." },
        { kind: "select", path: "box.port.ends", label: "Ends", options: [["both_flanged", "Both flanged"], ["one_flanged", "One flanged"], ["both_free", "Both free"]], hint: "End correction ΔL = k·r: 1.70 (both flanged), 1.46 (one), 1.22 (none)." },
        { kind: "select", path: "box.port.position", label: "Position", options: [["front", "Front baffle"], ["rear", "Rear panel"]], hint: "Where the port radiates (matters for the BEM radiation model)." },
      ],
    },
    {
      id: "pr",
      title: "Passive radiator",
      open: true,
      when: isPr,
      fields: [
        {
          kind: "select",
          path: "box.pr._preset",
          label: "Model",
          options: [["", "Custom"], ...radiators.map((p) => [p.name, p.name] as [string, string])],
          hint: "Load a passive radiator from its datasheet.",
          get: () => "",
          set: (d, v) => {
            const p = radiators.find((x) => x.name === v);
            if (p) d.box.pr = structuredClone(p.pr);
          },
        },
        { kind: "range", path: "box.pr.count", label: "Count", min: 1, max: 4, step: 1, int: true, hint: "Number of identical radiators." },
        { kind: "range", path: "box.pr.sp", label: "Sp", min: 20, max: 2000, step: 0.1, unit: "cm²", fixedUnit: true, log: true, hint: "Effective area of one radiator." },
        { kind: "range", path: "box.pr.mmp", label: "Mmp", min: 5, max: 2000, step: 1, unit: "g", log: true, hint: "Moving mass. Adding mass lowers the tuning.", when: prMech },
        { kind: "range", path: "box.pr.cmp", label: "Cmp", min: 0.02, max: 5, step: 0.001, unit: "mm/N", log: true, hint: "Suspension compliance.", when: prMech },
        { kind: "range", path: "box.pr.fp", label: "Fp", min: 5, max: 100, step: 0.1, unit: "Hz", hint: "Free-air resonance.", when: (d) => !prMech(d) },
        { kind: "range", path: "box.pr.vap", label: "Vap", min: 1, max: 600, step: 0.5, unit: "L", fixedUnit: true, log: true, hint: "Compliance volume.", when: (d) => !prMech(d) },
        { kind: "range", path: "box.pr.qmp", label: "Qmp", min: 1, max: 30, step: 0.1, hint: "Mechanical Q of the radiator." },
        { kind: "range", path: "box.pr.xmax", label: "Xmax", min: 1, max: 50, step: 0.5, unit: "mm", fixedUnit: true, hint: "Linear excursion of the radiator." },
        { kind: "select", path: "box.port.position", label: "Position", options: [["front", "Front baffle"], ["rear", "Rear panel"]], hint: "Where the radiator sits." },
      ],
    },
    {
      id: "cabinet",
      title: "Cabinet",
      hint: "outside size, for radiation",
      custom: "cabinet",
      fields: [
        {
          kind: "select",
          path: "cabinet.source",
          label: "Model",
          options: [["parametric", "Rounded box"], ["upload", "Upload a model"]],
          hint: "Rounded box from the sizes below, or your own cabinet model (STL/OBJ/3MF/PLY) with the cone and port placed by clicking.",
        },
        { kind: "range", path: "cabinet.width", label: "Width", min: 100, max: 1200, step: 1, unit: "mm", hint: "External width. A narrow baffle moves the baffle step up in frequency (≈ 115 / width m Hz).", when: parametric },
        { kind: "range", path: "cabinet.height", label: "Height", min: 100, max: 1500, step: 1, unit: "mm", hint: "External height.", when: parametric },
        { kind: "range", path: "cabinet.depth", label: "Depth", min: 100, max: 1000, step: 1, unit: "mm", hint: "External depth.", when: parametric },
        { kind: "range", path: "cabinet.edge_radius", label: "Edge radius", min: 0, max: 80, step: 0.5, unit: "mm", hint: "Roundover of the cabinet edges: softens edge diffraction ripple.", when: parametric },
        { kind: "range", path: "cabinet.wall", label: "Wall", min: 6, max: 40, step: 0.5, unit: "mm", hint: "Panel thickness. Sets the net volume, and the driver and ports must fit inside the walls." },
        { kind: "range", path: "drivers.0.y", label: "Driver height", min: -700, max: 700, step: 1, unit: "mm", hint: "Driver centre above the baffle centre. Drag it in the sketch below the 3D view.", when: parametric },
        { kind: "range", path: "drivers.0.x", label: "Driver offset", min: -500, max: 500, step: 1, unit: "mm", hint: "Horizontal offset. Non-zero breaks the left/right symmetry of the BEM model (2× slower).", when: parametric },
        { kind: "range", path: "cabinet.port_y", label: "Port height", min: -700, max: 700, step: 1, unit: "mm", hint: "Port / radiator centre above the panel centre. Kept inside the walls.", when: (d) => parametric(d) && (isVented(d) || isPr(d)) },
        { kind: "range", path: "cabinet.port_x", label: "Port offset", min: -500, max: 500, step: 1, unit: "mm", hint: "Horizontal offset of the port / radiator row. Kept inside the walls.", when: (d) => parametric(d) && (isVented(d) || isPr(d)) },
      ],
    },
    {
      id: "sim",
      title: "Conditions",
      hint: "drive & listening point",
      fields: [
        { kind: "range", path: "sim.voltage", label: "Voltage", min: 0.1, max: 100, step: 0.01, unit: "V", log: true, hint: "Drive level (rms). 2.83 V is 1 W into 8 Ω." },
        { kind: "range", path: "sim.rg", label: "Series R", min: 0, max: 3, step: 0.01, unit: "Ω", hint: "Cable and crossover series resistance (raises Qes)." },
        { kind: "select", path: "sim.space", label: "Space", options: [["half", "2π (in a wall)"], ["full", "4π (free field)"]], hint: "Lumped model radiation space. 2π matches catalogue sensitivity; 4π is 6 dB lower everywhere. The BEM model (Simulate) includes the real baffle step instead." },
        { kind: "range", path: "sim.distance", label: "Distance", min: 0.1, max: 10, step: 0.01, unit: "m", hint: "Listening distance." },
        { kind: "range", path: "sim.f_lo", label: "From", min: 1, max: 200, step: 1, unit: "Hz", log: true, hint: "Sweep start." },
        { kind: "range", path: "sim.f_hi", label: "To", min: 200, max: 20000, step: 10, unit: "Hz", log: true, hint: "Sweep end." },
      ],
    },
  ];
}
