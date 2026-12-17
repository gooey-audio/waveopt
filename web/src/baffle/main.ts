import "./style.css";
import { MeshView } from "./mesh_view";
import { splOf, type Cx } from "../bem/metrics";
import { ANGLES, dips, estimate, inputMix, mapFraction, mapFrequency, mix, phaseDifference, planeLabel, type Response } from "./acoustics";
import { addDriver, COLORS, decodeSetup, fieldKey, linkMix, MAX_DRIVERS, mixLabel, mixPreset, preset,
  problem, removeDriver, ROUTES, setMix, type Plane, type Route, type Setup, type Signal } from "./model";
import { responseCsv } from "./csv";
import { drawPlan, frame } from "./drawing";
import { chartAngle, degrees, drawCurve, mapGrid, paintMap } from "./plots";
import { solve, type Solution } from "./solver";

const el = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;
const input = (id: string) => el<HTMLInputElement>(id);
const select = (id: string) => el<HTMLSelectElement>(id);
const button = (id: string) => el<HTMLButtonElement>(id);
const plan = document.querySelector<SVGSVGElement>("#plan")!;
const curve = document.querySelector<SVGSVGElement>("#curve")!;
const map = el<HTMLCanvasElement>("map");
const meshView = new MeshView(el("mesh-canvas"), el("mesh-message"), el("coordinates"));
let showMesh = false;
const storageKey = "waveopt.baffle.v2";
const exampleLink = () => ["#pair", "#wide", "#ms"].includes(location.hash);
const setupLink = () => /^#v[12]=/.test(location.hash);
const clamp = (v: number, a: number, b: number) => Math.max(a, Math.min(b, v));
const round = (v: number) => +v.toFixed(2);
let noticeTimer = 0;
function notice(message: string) {
  el("notice").textContent = message;
  el("notice").hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = window.setTimeout(() => { el("notice").hidden = true; }, 3500);
}

function load(current?: Setup) {
  if (setupLink()) {
    try {
      const shared = decodeSetup(atob(location.hash.slice(4)));
      if (shared) return shared;
    } catch { /* bad base64 */ }
    notice("This link is invalid. Opened the horizontal pair.");
    return preset("pair");
  }
  // Short example URLs behave like the layout selector, including across tabs.
  if (!current) {
    try { current = decodeSetup(localStorage.getItem(storageKey) ?? localStorage.getItem("waveopt.baffle.v1") ?? "") ?? undefined; }
    catch { /* storage is optional */ }
  }
  return exampleLink() ? preset(location.hash.slice(1), current) : current ?? preset("pair");
}

let setup = load();
let selected = 0, angle = 30;
let metric: "spl" | "loss" = "spl";
let rows: Response[] = [];
let monoRows: Response[] = [];
let pinned: { setup: Setup; result?: Solution; rows: Response[] } | null = null;
let busy: { key: string; controller: AbortController; status: string } | null = null;
const cache = new Map<string, Solution>();
let solveError = "";
let solveKey = "";
let estimateKey = "";
let result: Solution | undefined;
let mapTimer = 0;
let lastMap = "";
const current = () => setup.design.drivers[selected];

interface State { setup: Setup; selected: number }
const past: State[] = [], future: State[] = [];
const snapshot = () => ({ setup: structuredClone(setup), selected });

function remember(before: State) {
  if (JSON.stringify(before.setup) === JSON.stringify(setup)) return;
  past.push(before);
  if (past.length > 80) past.shift();
  future.length = 0;
  syncHistory();
}
function syncHistory() {
  button("undo").disabled = !past.length;
  button("redo").disabled = !future.length;
  try {
    localStorage.setItem(storageKey, JSON.stringify(setup));
    if (setupLink() || exampleLink()) history.replaceState(null, "", location.pathname + location.search);
  } catch { /* storage is optional */ }
}
function edit(fn: () => void) {
  const before = snapshot();
  fn();
  remember(before);
  render();
}
function undo(from: State[], to: State[]) {
  const state = from.pop();
  if (!state) return;
  to.push(snapshot());
  setup = state.setup;
  selected = state.selected;
  syncHistory();
  render();
}
// Pasting another setup link into an already open tab changes only the hash.
// Handle it as an undoable layout change, without reloading the worker pool.
window.addEventListener("hashchange", () => {
  if (setupLink() || exampleLink()) edit(() => { setup = load(setup); selected = 0; });
});
button("undo").onclick = () => undo(past, future);
button("redo").onclick = () => undo(future, past);
window.addEventListener("keydown", e => {
  if (e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement) return;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
    e.preventDefault();
    (e.shiftKey ? button("redo") : button("undo")).click();
  }
});

function spacingAxis(): "x" | "y" | null {
  const drivers = setup.design.drivers;
  if (drivers.length !== 2) return null;
  if (drivers[0].y === drivers[1].y) return "x";
  return drivers[0].x === drivers[1].x ? "y" : null;
}

function spread(mm: number) {
  const axis = spacingAxis();
  if (!axis) return;
  const [a, b] = setup.design.drivers;
  const centre = (a[axis] + b[axis]) / 2;
  const delta = (a[axis] > b[axis] ? -1 : 1) * Math.min(mm / 2, 1000 - Math.abs(centre));
  a[axis] = centre - delta;
  b[axis] = centre + delta;
}

// Numeric fields commit on Enter or blur, so intermediate keystrokes such as
// a minus sign are never applied to the geometry or recorded as edits.
function numberField(id: string, apply: (n: number) => void) {
  const field = input(id);
  field.onkeydown = e => {
    if (e.key === "Enter") field.blur();
    if (e.key === "Escape") { render(); field.blur(); }
  };
  field.onchange = () => {
    const n = field.valueAsNumber;
    if (!Number.isFinite(n) || n < +field.min || n > +field.max || (["low", "high"].includes(id) && n > 0 && n < 10)) {
      notice(`Enter a value from ${field.min} to ${field.max}${["low", "high"].includes(id) ? " (0 or at least 10 Hz)" : ""}.`);
      render();
      return;
    }
    edit(() => apply(round(n)));
  };
}

for (const key of ["width", "height", "depth"] as const) numberField(key, v => { setup.design[key] = v; });
for (const key of ["x", "y", "diameter", "gain", "delay", "high", "low"] as const)
  numberField(key, v => { current()[key] = v; });
for (const key of ["mouth", "depth", "offset", "tilt"] as const)
  numberField(key === "depth" ? "guide-depth" : key, v => { if (current().guide) current().guide![key] = v; });
numberField("distance", v => { setup.distance = v; });
numberField("frequency", v => { setup.frequency = Math.round(v); });
numberField("angle", v => { angle = Math.round(v); });
numberField("spacing-mm", spread);
for (const key of ["mute", "invert"] as const) input(key).onchange = () => edit(() => { current()[key] = input(key).checked; });
select("route").onchange = () => edit(() => {
  const [mid, side] = ROUTES[select("route").value as Route];
  setMix(setup.design, selected, mid, side);
});
select("mirror").onchange = () => edit(() => {
  const partner = select("mirror").value;
  linkMix(setup.design, selected, partner === "" ? undefined : Number(partner));
});
button("test-stereo").onclick = () => edit(() => {
  setup.signal = "stereo";
  if (Math.abs(setup.correlation) === 1) setup.correlation = 0.5;
});
select("signal").onchange = () => edit(() => { setup.signal = select("signal").value as Signal; });
select("edge").onchange = () => edit(() => { setup.edge = +select("edge").value; });
input("guide").onchange = () => edit(() => {
  const d = current();
  d.guide = input("guide").checked ? { mouth: d.diameter + 30, depth: 20, offset: 0, tilt: 0, flare: 0 } : null;
});
select("layouts").onchange = () => edit(() => {
  setup = preset(select("layouts").value, setup);
  selected = 0;
  select("layouts").value = "";
});

function slider(id: string, apply: (n: number) => void) {
  const field = input(id);
  let start: State | null = null;
  field.oninput = () => {
    start ??= snapshot();
    apply(+field.value);
    render();
  };
  field.onchange = () => { if (start) remember(start); start = null; };
}
slider("spacing", spread);
for (const key of ["mid", "side"] as const) {
  const change = (n: number) => setMix(setup.design, selected, key === "mid" ? n : current().mid, key === "side" ? n : current().side);
  slider(key + "-slider", change);
  numberField(key, change);
}
slider("corr-slider", n => { setup.correlation = n; });
numberField("correlation", n => { setup.correlation = n; });
slider("size-slider", n => { current().diameter = n; });
slider("freq-slider", n => { setup.frequency = n; });
slider("flare", n => { if (current().guide) current().guide!.flare = n; });
input("angle-slider").oninput = () => setMic(+input("angle-slider").value);
el("planes").onclick = e => {
  const plane = (e.target as HTMLElement).dataset.plane as Plane | undefined;
  if (plane) edit(() => { setup.plane = plane; });
};
el("metrics").onclick = e => {
  const key = (e.target as HTMLElement).dataset.metric as typeof metric | undefined;
  if (key) { metric = key; render(); }
};

button("add").onclick = () => edit(() => {
  const size = current().diameter;
  const added = addDriver(setup.design, size);
  if (!added) { notice("No open position found. Make space or enlarge the cabinet."); return; }
  setup.design.drivers.push(added);
  selected = setup.design.drivers.length - 1;
  if (added.diameter < size)
    notice(`Placed a ${added.diameter} mm driver in the available space.`);
});
button("remove").onclick = () => edit(() => {
  if (setup.design.drivers.length < 2) return;
  removeDriver(setup.design, selected);
  selected = Math.min(selected, setup.design.drivers.length - 1);
});
el("drivers").onclick = e => {
  const target = (e.target as HTMLElement).closest<HTMLButtonElement>("[data-index]");
  if (target) { selected = Number(target.dataset.index); render(); }
};

let drag: { before: State; pointer: number; x: number; y: number; resize: boolean } | undefined;
plan.onpointerdown = e => {
  const target = e.target as SVGElement;
  const driver = target.closest<SVGGElement>("[data-driver]");
  if (!driver || drag || e.button !== 0) return;
  if (document.activeElement instanceof HTMLInputElement) document.activeElement.blur();
  selected = Number(driver.dataset.driver);
  drag = { before: snapshot(), x: e.clientX, y: e.clientY, pointer: e.pointerId, resize: !!target.closest("[data-resize]") };
  plan.setPointerCapture(e.pointerId);
  plan.classList.add("dragging");
  render();
};
plan.onpointermove = e => {
  if (!drag || drag.pointer !== e.pointerId) return;
  const { k } = frame(plan, setup.design);
  const d = current(), original = drag.before.setup.design.drivers[selected];
  const dx = (e.clientX - drag.x) / k, dy = (drag.y - e.clientY) / k;
  const step = input("snap").checked && !e.altKey ? 5 : 0.5;
  const snap = (v: number) => Math.round(v / step) * step;
  if (drag.resize) {
    const tilt = (d.guide?.tilt ?? 0) * Math.PI / 180;
    d.diameter = clamp(snap(original.diameter + dx * 2 / Math.cos(tilt)), 10, 500);
  } else {
    const w = setup.design.width / 2, h = setup.design.height / 2;
    d.x = clamp(Math.abs(dx) < 0.25 ? original.x : snap(original.x + dx), -w, w);
    d.y = clamp(Math.abs(dy) < 0.25 ? original.y : snap(original.y + dy), -h, h);
  }
  render();
};
plan.onlostpointercapture = e => {
  if (drag && drag.pointer === e.pointerId) {
    remember(drag.before);
    drag = undefined;
    plan.classList.remove("dragging");
  }
};

function scrub(node: HTMLElement | SVGSVGElement, update: (event: PointerEvent) => void) {
  let start: State | undefined;
  node.addEventListener("pointerdown", event => {
    const e = event as PointerEvent;
    if (e.button !== 0 || start) return;
    start = snapshot();
    node.setPointerCapture(e.pointerId);
    update(e);
  });
  node.addEventListener("pointermove", event => {
    const e = event as PointerEvent;
    if (node.hasPointerCapture(e.pointerId)) update(e);
  });
  node.addEventListener("lostpointercapture", () => {
    if (start) remember(start);
    start = undefined;
  });
}
scrub(curve, e => setMic(chartAngle(curve, e.clientX)));
scrub(el("map-wrap"), e => {
  const rect = map.getBoundingClientRect();
  angle = clamp(Math.round(180 * (e.clientX - rect.left) / rect.width) - 90, -90, 90);
  setup.frequency = Math.round(mapFrequency(clamp((rect.bottom - e.clientY) / rect.height, 0, 1)));
  render();
});

function view(mesh: boolean) {
  showMesh = mesh;
  button("mesh").classList.toggle("on", mesh);
  button("front").classList.toggle("on", !mesh);
  button("mesh").setAttribute("aria-pressed", String(mesh));
  button("front").setAttribute("aria-pressed", String(!mesh));
  el("grid-options").hidden = mesh;
  plan.toggleAttribute("hidden", mesh);
  el("mesh-view").hidden = button("reframe").hidden = !mesh;
  el("drawing-help").textContent = mesh ? "Drag to orbit · Scroll to zoom" : "Drag to move · Pull the handle to resize";
  if (!mesh) meshView.hide();
  render();
}
button("front").onclick = () => view(false);
button("mesh").onclick = () => view(true);
button("reframe").onclick = () => meshView.reset();
button("toggle-model").onclick = () => {
  estimateKey = result ? solveKey : "";
  render();
};

button("pin").onclick = () => {
  pinned = { setup: structuredClone(setup), result, rows };
  render();
};
button("clear").onclick = () => { pinned = null; render(); };
button("restore").onclick = () => edit(() => {
  if (!pinned) return;
  setup = structuredClone(pinned.setup);
  if (pinned.result) cache.set(fieldKey(setup), pinned.result);
  estimateKey = pinned.result ? "" : fieldKey(setup);
  selected = 0;
});
button("share").onclick = async () => {
  const url = new URL(location.href);
  url.hash = "v2=" + btoa(JSON.stringify(setup));
  try { await navigator.clipboard.writeText(url.href); notice("Copied setup link. BEM results stay in this tab."); }
  catch { window.prompt("Copy this setup link", url.href); }
};
button("export").onclick = () => {
  const csv = responseCsv(setup, rows, result ? "bem" : "estimate");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
  a.download = `baffle-${result ? "bem" : "estimate"}-${setup.frequency}Hz.csv`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
};

button("solve").onclick = async () => {
  if (busy) {
    busy.controller.abort();
    busy = null;
    render();
    return;
  }
  if (problem(setup)) return;
  estimateKey = "";
  if (cache.has(solveKey)) { render(); return; }
  const job = { key: fieldKey(setup), controller: new AbortController(), status: "Preparing cabinet mesh…" };
  busy = job;
  solveError = "";
  render();
  try {
    const solved = await solve(structuredClone(setup), job.controller.signal, message => {
      if (busy === job) { job.status = message; showStatus(); }
    });
    if (busy !== job) return;
    cache.set(job.key, solved);
    if (cache.size > 8) cache.delete(cache.keys().next().value!);
  } catch (e) {
    if (busy === job) solveError = String(e instanceof Error ? e.message : e);
  } finally {
    if (busy === job) { busy = null; render(); }
  }
};

function showStatus() {
  const error = problem(setup);
  const run = button("solve");
  run.textContent = busy ? "Cancel BEM" : result ? "BEM solved" : cache.has(solveKey) ? "Show BEM" : "Run BEM";
  button("toggle-model").hidden = !cache.has(solveKey) || !!error;
  button("toggle-model").textContent = result ? "Show estimate" : "Show BEM";
  run.disabled = !busy && (!!error || !!result);
  run.classList.toggle("busy", !!busy);
  const status = el("status");
  const coarse = result && setup.frequency > result.guideline;
  status.classList.toggle("caution", !!(error || solveError || coarse || result?.warnings.length));
  if (busy) status.textContent = busy.status;
  else if (error || solveError) status.textContent = error || solveError;
  else if (result) {
    status.textContent = [
      `${result.triangles.toLocaleString()} triangles · ${setup.frequency} Hz · Both arcs solved. DSP edits reuse these fields.`,
      ...(coarse ? [`Fewer than 6 edges per wavelength above ${Math.floor(result.guideline)} Hz. Check a finer mesh.`] : []),
      ...result.warnings,
    ].join(" ");
  } else if (cache.has(solveKey)) status.textContent = "Showing the live estimate. The BEM result is available for this layout.";
  else status.textContent = `Run BEM at ${setup.frequency} Hz to include cabinet diffraction and guide walls. The estimate uses circular pistons only.`;
}

const levelText = (p: Cx) => Math.hypot(...p) ? splOf(p).toFixed(1) : "—";

function showLoss(id: string, loss: number | null | undefined) {
  el(id).textContent = loss == null ? "—" : loss >= 120 ? "≥120 dB" : loss.toFixed(1) + " dB";
  el(id).classList.toggle("severe", (loss ?? 0) >= 10);
}

function setMic(value: number) {
  angle = clamp(Math.round(value), -90, 90);
  input("angle").value = input("angle-slider").value = String(angle);
  el("map-x").style.left = (angle + 90) / 1.8 + "%";
  el("map-y").style.bottom = 100 * mapFraction(setup.frequency) + "%";
  const comparable = pinned && pinned.setup.frequency === setup.frequency && pinned.setup.plane === setup.plane
    && pinned.setup.distance === setup.distance && pinned.setup.signal === setup.signal
    && (setup.signal !== "stereo" || pinned.setup.correlation === setup.correlation);
  drawCurve(curve, rows, comparable ? pinned!.rows : undefined, metric, angle, !!result);
  el("reference").hidden = !pinned;
  if (pinned) {
    const p = pinned.setup;
    const signal = p.signal === "stereo" ? "stereo " + p.correlation : p.signal;
    el("ref-text").textContent = `${comparable ? "┄" : "Hidden ·"} ${pinned.result ? "BEM" : "Estimate"} · ${p.frequency} Hz · ${p.distance} m · ${planeLabel(p.plane)} · ${signal}`;
  }
  const mic = rows[angle + 90];
  el("mic").textContent = degrees(angle);
  el("level").textContent = mic?.loss == null ? "—" : mic.spl < -120 ? "< −120 dB" : mic.spl.toFixed(1) + " dB";
  showLoss("loss", mic?.loss);
  showLoss("mono-loss", monoRows[angle + 90]?.loss);
  const first = mic?.parts.findIndex(p => Math.hypot(...p) > 0) ?? -1;
  const stereo = setup.signal === "stereo";
  el("level-header").textContent = stereo ? "Mid dB" : "dB SPL";
  el("phase-header").textContent = stereo ? "Side dB" : first < 0 ? "Phase" : "Phase vs D" + (first + 1);
  el("contributions").innerHTML = mic?.parts.map((p, i) => {
    const d = setup.design.drivers[i];
    const side = mic.side?.parts[i];
    const delta = first < 0 || stereo ? null : phaseDifference(p, mic.parts[first]);
    const last = side ? levelText(side) : delta === null ? "—" : degrees(Math.round(delta));
    return `<tr><td>${dot(i)}D${i+1} · ${d.mute ? "Muted" : mixLabel(d)}</td>
      <td>${levelText(p)}</td><td>${last}</td></tr>`;
  }).join("") ?? "";
}

function dot(i: number) { return `<i class="dot" style="--driver:${COLORS[i]}"></i>`; }

function syncMix() {
  const { design, signal, correlation } = setup;
  const d = current();
  const stereo = signal === "stereo";
  select("route").value = mixPreset(d);
  for (const key of ["mid", "side"] as const) input(key).value = input(key + "-slider").value = String(d[key]);
  const mirror = select("mirror");
  el("mirror-row").hidden = design.drivers.length < 2;
  mirror.innerHTML = '<option value="">Independent</option>' + design.drivers.map((other, i) => {
    if (i === selected) return "";
    const linked = other.mirror !== undefined && other.mirror !== selected;
    return `<option value="${i}" ${linked ? "disabled" : ""}>D${i+1} · ${linked ? "already linked" : "opposite Side"}</option>`;
  }).join("");
  mirror.value = String(d.mirror ?? "");
  const left = +(100 * inputMix(d, "left")).toFixed(3);
  const right = +(100 * inputMix(d, "right")).toFixed(3);
  el("mix-equivalent").textContent = `D${selected+1} input = ${left}% L ${right < 0 ? "−" : "+"} ${Math.abs(right)}% R`.replace("-", "−");
  const mono = signal === "mono" || (stereo && correlation === 1);
  const sideOnly = signal === "side" || (stereo && correlation === -1);
  const silent = d.mute || (!d.mid && !d.side) || (mono && !d.mid) || (sideOnly && !d.side)
    || (!stereo && !inputMix(d, signal));
  const hint = d.mute ? "Muted." : !d.mid && !d.side ? "Both gains are zero." :
    mono ? "Mono has no Side." : sideOnly ? "Pure Side has no Mid." :
    silent ? "Mid and Side cancel in this input mix." :
    "100% keeps the full signal. Negative gains flip polarity.";
  el("mix-hint").textContent = (silent ? `D${selected+1} silent · ` : "") + hint;
  el("mix-hint").classList.toggle("silent", silent);
  button("test-stereo").hidden = d.mute || (!d.mid && !d.side) || !(mono || sideOnly || silent);
  el("stereo-input").hidden = !stereo;
  el("mono-check").hidden = !stereo;
  el("loss-label").textContent = stereo ? "Stereo loss" : signal === "mono" ? "Mono loss" : "Cancellation";
  input("correlation").value = input("corr-slider").value = String(correlation);
  el("corr-hint").textContent = `Input power · ${round(50 * (1 + correlation))}% Mid · ${round(50 * (1 - correlation))}% Side`;
  el("reading-note").textContent = "Unit drive is 1 L/s RMS. " + (stereo
    ? "Stereo includes Mid and Side. Mono loss checks centred content at the same mic with L = R."
    : "Cancellation compares the complex sum with the sum of individual magnitudes.");
}

function syncControls() {
  const { design } = setup;
  const d = current();
  for (const key of ["width", "height", "depth"] as const) input(key).value = String(design[key]);
  syncMix();
  for (const key of ["x", "y", "diameter", "gain", "delay", "high", "low"] as const)
    input(key).value = String(d[key]);
  for (const key of ["distance", "frequency"] as const) input(key).value = String(setup[key]);
  for (const key of ["signal", "edge"] as const) select(key).value = String(setup[key]);
  input("size-slider").value = String(d.diameter);
  input("freq-slider").value = String(setup.frequency);
  for (const key of ["mute", "invert"] as const) input(key).checked = d[key];
  input("guide").checked = !!d.guide;
  el("guide-fields").hidden = !d.guide;
  if (d.guide) {
    for (const key of ["mouth", "depth", "tilt", "offset", "flare"] as const)
      input(key === "depth" ? "guide-depth" : key).value = String(d.guide[key]);
    el("flare-value").textContent = d.guide.flare.toFixed(2);
  }
  const axis = spacingAxis();
  el("spacing-control").hidden = !axis;
  if (axis) {
    const [a, b] = design.drivers;
    input("spacing").max = String(axis === "x" ? design.width : design.height);
    input("spacing").value = input("spacing-mm").value = String(round(Math.abs(a[axis]-b[axis])));
  }
  el("count").textContent = `${design.drivers.length} / ${MAX_DRIVERS}`;
  el("current").innerHTML = dot(selected) + `D${selected+1} · Geometry`;
  document.body.style.setProperty("--driver", COLORS[selected]);
  el("area").textContent = `Piston area · ${(Math.PI * d.diameter ** 2 / 400).toFixed(1)} cm²`;
  button("add").disabled = design.drivers.length === MAX_DRIVERS;
  button("remove").disabled = design.drivers.length < 2;
  const list = el("drivers");
  list.innerHTML = design.drivers.map((driver, i) =>
    `<button data-index="${i}" aria-pressed="${i === selected}" style="--driver:${COLORS[i]}">
      <span>${dot(i)}D${i+1}</span><small>${driver.mute ? "Muted" : mixLabel(driver)}${driver.guide ? " · guide" : ""}</small>
      <span>Ø ${driver.diameter} mm</span></button>`
  ).join("");
  // Keep newly added drivers visible inside the list without scrolling the page.
  const row = list.children[selected].getBoundingClientRect();
  const bounds = list.getBoundingClientRect();
  list.scrollTop += Math.max(0, row.bottom - bounds.bottom) + Math.min(0, row.top - bounds.top);
  for (const b of document.querySelectorAll<HTMLButtonElement>("[data-plane], [data-metric]")) {
    const on = b.dataset.plane === setup.plane || b.dataset.metric === metric;
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", String(on));
  }
  if (!showMesh) el("coordinates").textContent = `D${selected+1}   ·   X ${round(d.x)}   Y ${round(d.y)} mm`;
  el("dimensions").textContent = `${design.width} × ${design.height} × ${design.depth} mm`;
}

function render() {
  const key = fieldKey(setup);
  if (key !== solveKey) {
    busy?.controller.abort();
    busy = null;
    solveError = "";
    solveKey = key;
  }
  const error = problem(setup);
  result = error || estimateKey === key ? undefined : cache.get(key);
  syncControls();
  if (showMesh) meshView.update(setup, error);
  else drawPlan(plan, setup.design, selected);
  el("warning").textContent = error;
  el("warning").hidden = !error;
  showStatus();
  const cut = (s: Setup) => error ? [] : result ? mix(s, result.fields) : estimate(s);
  rows = cut(setup);
  // The input may contain no Mid at all (correlation −1). Evaluate an
  // independent mono stimulus using the same transfer fields even then.
  monoRows = setup.signal === "stereo" ? cut({ ...setup, signal: "mono" }) : [];
  el("model").textContent = result ? "Cabinet BEM" : "Live estimate";
  el("model").classList.toggle("solved", !!result);
  button("pin").disabled = button("export").disabled = !!error;
  button("pin").textContent = pinned ? "Replace reference" : "Pin reference";
  const notches = dips(rows).slice(0, 6).sort((a, b) => a - b);
  const links = el("dips");
  links.textContent = error ? "" : rows[0]?.loss === null ? "Check source routing and mute settings." :
    notches.length ? "Dips" : "No isolated cancellation dips ≥ 3 dB";
  for (const i of notches) {
    const b = document.createElement("button");
    b.textContent = degrees(ANGLES[i]);
    b.title = rows[i].loss!.toFixed(1) + " dB cancellation";
    b.onclick = () => setMic(ANGLES[i]);
    links.appendChild(b);
  }
  setMic(angle);
  const mapKey = JSON.stringify([setup.design, setup.distance, setup.plane, setup.signal, setup.correlation]);
  if (mapKey !== lastMap) {
    lastMap = mapKey;
    clearTimeout(mapTimer);
    if (error) map.getContext("2d")!.clearRect(0, 0, map.width, map.height);
    else mapTimer = window.setTimeout(() => paintMap(map, setup), 60);
  }
}

mapGrid(el("map-grid"), document.querySelector<HTMLElement>(".scale i")!);
render();
const resize = new ResizeObserver(() => {
  if (!showMesh) drawPlan(plan, setup.design, selected);
  setMic(angle);
});
resize.observe(plan);
resize.observe(curve);
