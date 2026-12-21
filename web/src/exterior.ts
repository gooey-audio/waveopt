import "./styles.css";
import "./exterior.css";
import { mix, portFlow, program, velocity, type Complex, type Program, type Row } from "./exterior_mix";
import { preview, label, colors, type Body } from "./exterior_view";
import { plot } from "./exterior_plot";

type Geometry = { kind: "tagged-exterior-v1"; stl: string; map: unknown; edge_mm: number; origin_mm: number[] };
type Saved = { geometry: Geometry; frequencies: number[]; drives: Program };
const $ = <T extends HTMLElement = HTMLInputElement>(id: string) => document.getElementById(id) as T;
const status = (s: string) => ($("status").textContent = s);
const select = (id: string) => $<HTMLSelectElement>(id);
let geometry: Geometry, body: Body, view: ReturnType<typeof preview> | undefined;
let drives: Program,
  settings: unknown,
  rows: Row[] = [];
let stopping = false;

async function request(path: string, g?: Geometry) {
  const response = await fetch(
    "/api/exterior/" + path,
    g ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(g) } : {},
  );
  if (!response.headers.get("content-type")?.includes("json"))
    throw new Error("Open this page through the local WaveOpt Studio server.");
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Invalid exterior request");
  return data;
}

function update() {
  plot(rows, body.sources, drives);
  $("export").disabled = !rows.length;
}
function clear() {
  rows = [];
  select("freq").replaceChildren();
  if (body) update();
}
function busy(running: boolean) {
  for (const id of ["load", "open", "fixture", "edge", "hz", "origin", "fine", "screen", "save", "run"])
    $(id).disabled = running || (!body && ["run", "save"].includes(id));
  if (body && body.matrix_bytes > 512e6) $("run").disabled = true;
}
async function task(action: () => Promise<void>) {
  busy(true);
  try {
    await action();
  } catch (e) {
    status(String(e));
  } finally {
    busy(false);
  }
}
function setProgram(p: Program, active = "") {
  drives = p;
  $("drives").replaceChildren();
  for (const [i, s] of body.sources.entries()) {
    const tr = document.createElement("tr"),
      d = p[s.id];
    const cell = () => tr.appendChild(document.createElement("td"));
    const name = cell();
    name.style.color = colors[i % colors.length];
    name.textContent = label(s);
    cell().textContent = (s.area_m2 * 1e4).toFixed(2);
    function field(title: string, value: number, set: (x: number) => void) {
      const input = cell().appendChild(document.createElement("input"));
      input.type = "number";
      input.step = "any";
      input.value = String(value);
      input.setAttribute("aria-label", label(s) + " " + title);
      input.required = true;
      input.max = title === "gain" ? "200" : "1000000";
      input.min = "-" + input.max;
      input.onblur = () => {
        if (!input.validity.valid) input.value = String(value);
      };
      input.oninput = () => {
        if (
          !Number.isFinite(input.valueAsNumber) ||
          Math.abs(input.valueAsNumber) > 1e6 ||
          (title === "gain" && Math.abs(input.valueAsNumber) > 200)
        )
          return;
        value = input.valueAsNumber;
        set(value);
        mark("");
        update();
      };
    }
    field("real", d.input[0], (x) => (d.input[0] = x));
    field("imaginary", d.input[1], (x) => (d.input[1] = x));
    field("gain", d.gain, (x) => (d.gain = x));
    field("delay", d.delayMs, (x) => (d.delayMs = x));
    const invert = cell().appendChild(document.createElement("input"));
    invert.type = "checkbox";
    invert.checked = d.inverted;
    invert.setAttribute("aria-label", "Invert " + label(s));
    invert.onchange = () => {
      d.inverted = invert.checked;
      mark("");
      update();
    };
    const solo = cell().appendChild(document.createElement("button"));
    solo.textContent = "Solo";
    solo.onclick = () => setProgram(program(body.sources, { [s.id]: [1, 0] }), s.id);
    $("drives").append(tr);
  }
  mark(active);
  update();
}
function mark(active: string) {
  for (const el of $("presets").querySelectorAll("button")) el.classList.toggle("active", el.dataset.id === active);
}
function controls(saved?: Program) {
  const sources = body.sources;
  const ids = sources.map((s) => s.id);
  const hf = ids.includes("hf_left") && ids.includes("hf_right");
  const presets = $("presets");
  presets.replaceChildren();
  function button(name: string, key: string, fn: () => Program) {
    const btn = presets.appendChild(document.createElement("button"));
    btn.textContent = name;
    btn.dataset.id = key;
    btn.onclick = () => setProgram(fn(), key);
  }
  const unit: Complex = [1, 0];
  const fixed = (title: string, key: string, values: Record<string, Complex>) =>
    button(title, key, () => program(sources, values));
  const sum = { hf_left: unit, hf_right: unit };
  if (hf) {
    fixed("HF left", "hf_left", { hf_left: unit });
    fixed("HF right", "hf_right", { hf_right: unit });
    fixed("Sum", "sum", sum);
    fixed("Difference", "difference", { hf_left: unit, hf_right: [-1, 0] });
  }
  if (ids.includes("woofer")) fixed("Woofer", "woofer", { woofer: unit });
  if (hf && ["woofer", "port_left", "port_right"].every((k) => ids.includes(k)))
    fixed("Custom mix", "custom", {
      woofer: [0.1, 0],
      port_left: [0, 0.4],
      port_right: [-0.2, 0],
      hf_left: unit,
      hf_right: [0.6, -0.3],
    });
  if (sources.filter((s) => s.role === "port").length === 2)
    button("Ports · 1 L/s total", "ports", () => portFlow(sources, [0.001, 0]));
  if (hf) button("Swap HF inputs", "swap", () => ({ ...drives, hf_left: drives.hf_right, hf_right: drives.hf_left }));
  select("metric").selectedIndex = 0;
  for (const i of [3, 4, 5]) select("metric").options[i].disabled = !hf;
  setProgram(saved ?? program(sources, hf ? sum : {}), saved ? "" : hf ? "sum" : "");
}
async function load(g: Geometry, saved?: Saved) {
  status("Checking facets and source map…");
  const next: Body = await request("preview", g);
  if (saved)
    for (const { id } of next.sources) {
      const d = saved.drives[id];
      if (
        !d ||
        Math.abs(d.gain) > 200 ||
        (d.filter &&
          Object.values(d.filter).some((z) => !Array.isArray(z) || z.length !== 2 || !z.every(Number.isFinite))) ||
        d.input.length !== 2 ||
        ![...d.input, d.gain, d.delayMs].every(Number.isFinite) ||
        typeof d.inverted !== "boolean"
      )
        throw new Error("Invalid saved drive");
    }
  clear();
  geometry = g;
  $("edge").value = String(g.edge_mm);
  $("origin").value = g.origin_mm.join(", ");
  if (saved) $("hz").value = saved.frequencies.join(", ");
  showBody(next, saved?.drives);
  status(
    body.matrix_bytes > 512e6
      ? "Preview only. One matrix exceeds the 512 MB local solve budget. Select Smoke to solve."
      : "Geometry verified. Ready for a native basis solve.",
  );
}
function showBody(next: Body, saved?: Program) {
  body = next;
  view?.dispose();
  view = preview($("view"), body);
  view.ghost($("ghost").checked);
  $("mesh").textContent =
    `${body.unknowns.toLocaleString()} unknowns · ${body.cabinet_depth_mm.toFixed(1)} mm deep · ${(body.matrix_bytes / 1e6).toFixed(1)} MB per dense matrix before LU`;
  $("regions").textContent = Object.entries(body.max_edges_mm)
    .map(([k, v]) => k + " " + v.toFixed(2) + " mm")
    .join(" · ");
  controls(saved);
}
function numbers(id: string) {
  const values = $(id)
    .value.trim()
    .split(/[,\s]+/)
    .map(Number);
  if (!values.every(Number.isFinite)) throw new Error("Enter comma-separated numbers");
  return values;
}
function frequencies() {
  const values = [...new Set(numbers("hz"))].sort((a, b) => a - b);
  if (values[0] <= 0) throw new Error("Frequencies must be positive");
  return values;
}
function inputs() {
  const origin_mm = numbers("origin");
  if (origin_mm.length !== 3) throw new Error("Enter origin X, Y, Z in millimetres");
  return { ...geometry, origin_mm, edge_mm: Number($("edge").value) };
}
async function run() {
  const g = inputs(),
    fs = frequencies();
  if (g.edge_mm !== geometry.edge_mm) await load(g, { geometry: g, frequencies: fs, drives });
  if (body.matrix_bytes > 512e6) return;
  geometry = g;
  clear();
  stopping = false;
  $("stop").hidden = false;
  try {
    for (const hz of fs) {
      status(`Solving ${hz} Hz · ${rows.length + 1} of ${fs.length}`);
      const result = await request("basis?hz=" + hz, g);
      settings = result.settings;
      rows.push(result.rows[0]);
      select("freq").add(new Option(hz + " Hz"));
      update();
      if (stopping) break;
    }
    status(`${rows.length} of ${fs.length} frequencies ready. Drive changes now mix locally.`);
  } finally {
    $("stop").hidden = true;
  }
}
function download(name: string, data: unknown) {
  const a = document.createElement("a");
  a.download = name;
  a.href = URL.createObjectURL(new Blob([JSON.stringify(data)], { type: "application/json" }));
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}
$("save").onclick = () =>
  task(async () => download("exterior.case.json", { geometry: inputs(), frequencies: frequencies(), drives }));
$("export").onclick = () =>
  download("exterior.fields.json", {
    settings,
    drives,
    limits: { unknowns: body.unknowns, matrix_bytes: body.matrix_bytes, max_edges_mm: body.max_edges_mm },
    rows: rows.map((row) => {
      const v = body.sources.map((s) => velocity(drives[s.id], row.hz));
      const columns = row.pressure_pa_per_m_s;
      const pressure = columns[0].map((planes, i) =>
        planes.map((_, j) =>
          mix(
            columns.map((c) => c[i][j]),
            v,
          ),
        ),
      );
      return { ...row, velocity_m_s: v, mix_pa: pressure };
    }),
  });
$("open").onclick = () => $("case").click();
$("case").onchange = () =>
  task(async () => {
    const file = $("case").files![0];
    $("case").value = "";
    const saved: Saved = JSON.parse(await file.text());
    await load(saved.geometry, saved);
    select("fixture").value = "upload";
  });
$("load").onclick = () => $("files").click();
$("files").onchange = () =>
  task(async () => {
    const files = Array.from($("files").files!);
    $("files").value = "";
    const stl = files.find((f) => /\.stl$/i.test(f.name)),
      map = files.find((f) => /\.json$/i.test(f.name));
    if (!stl || !map || files.length !== 2) throw new Error("Select one binary STL and its sources.json together");
    const bytes = new Uint8Array(await stl.arrayBuffer());
    let data = "";
    for (let i = 0; i < bytes.length; i += 32768) data += String.fromCharCode(...bytes.subarray(i, i + 32768));
    await load({
      kind: "tagged-exterior-v1",
      stl: btoa(data),
      map: JSON.parse(await map.text()),
      origin_mm: [0, 0, 0],
      edge_mm: 0,
    });
    select("fixture").value = "upload";
  });
$("reset").onclick = () => view?.reset();
$("ghost").onchange = () => view?.ghost($("ghost").checked);
$("run").onclick = () => task(run);
$("stop").onclick = () => {
  stopping = true;
};
for (const id of ["freq", "plane", "distance", "metric", "map-range"])
  $(id).onchange = () => {
    if (body) update();
  };
for (const id of ["coherence", "crossphase"]) $(id).oninput = update;
for (const id of ["hz", "origin", "edge"])
  $(id).oninput = () => {
    clear();
    if (body) status("Setup changed. Solve to refresh the basis.");
    if (id === "edge" && body) $("run").disabled = body.matrix_bytes > 512e6 && Number($("edge").value) >= geometry.edge_mm;
  };
$("screen").onclick = () => {
  clear();
  $("hz").value =
    "43, 100, 200, 300, 500, 800, 1000, 1500, 2000, 2500, 2600, 3000, 3500, 4000, 4500, 4700, 5000, 5500, 6000";
};
$("fine").onclick = () => {
  clear();
  $("hz").value = Array.from({ length: 61 }, (_, i) => 4000 + i * 25).join(", ");
};
function fixture() {
  return task(async () => load(await request("example/" + select("fixture").value)));
}
async function replay() {
  for (const id of ["native", "load", "open", "save"]) $(id).hidden = true;
  $("replay").hidden = false;
  $("fixture").disabled = true;
  status("Loading recorded fields…");
  const response = await fetch("/exterior-preview.json");
  if (!response.ok) throw new Error("Recorded fields unavailable");
  const data = await response.json();
  settings = data.settings;
  function selectMesh() {
    clear();
    const full = select("fixture").value === "full";
    showBody(full ? data.full : data.smoke);
    status("");
    $("empty").textContent = "Select Smoke to experiment with the recorded fields.";
    if (full) return;
    rows = data.rows;
    for (const row of rows) select("freq").add(new Option(row.hz + " Hz", String(row.hz), false, row.hz === 2600));
    update();
  }
  selectMesh();
  $("fixture").disabled = false;
  $("fixture").onchange = selectMesh;
}
if (import.meta.env.VITE_EXTERIOR_PREVIEW === "1") {
  replay().catch((e) => status(String(e)));
} else {
  $("fixture").onchange = fixture;
  fixture();
}
