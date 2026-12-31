import { api } from "./api";
import { root } from "./exterior_dom";
import { preview, colors, type Body } from "./exterior_view";
import { program, type Program, type Row, type Complex } from "./exterior_mix";
import { plot } from "./exterior_plot";
import layout from "./multi.html?raw";
import coverage from "./coverage.html?raw";
import css from "./multi.css?inline";

const $ = <T extends HTMLElement = HTMLElement>(id: string) => root.getElementById(id) as T;
const select = (id: string) => $<HTMLSelectElement>(id);
const button = (id: string) => $<HTMLButtonElement>(id);
type Basis = { settings: unknown; limits: unknown; rows: Row[] };
let current = "";
let generation = 0;
let view: ReturnType<typeof preview> | undefined;

function download(name: string, data: unknown) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([JSON.stringify(data)], { type: "application/json" }));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

export function show(id: string, labelled: boolean) {
  if (id === current) return;
  current = id;
  root.innerHTML = `<style>${css}</style>${layout}`;
  $("plots").innerHTML = coverage;
  $("delete").onclick = () => document.getElementById("delete-import")!.click();
  select("tier").hidden = labelled;
  const base = "/api/multi/" + encodeURIComponent(id);
  let drives: Program | undefined;
  let solo: string | null = null;
  const load = async () => {
    const token = ++generation;
    const tier = select("tier").value;
    const path = base + "/analyze?tier=" + tier;
    const solve = button("solve");
    const stop = button("stop");
    const status = $("status");
    const frequencies = select("freq");
    const fields = button("fields");
    const save = button("save");
    const unit = button("unit");
    const restore = button("restore");
    const link = $<HTMLAnchorElement>("case");
    link.removeAttribute("href");
    stop.hidden = true;
    solve.disabled = save.disabled = fields.disabled = unit.disabled = restore.disabled = true;
    view?.dispose();
    view = undefined;
    for (const key of ["view", "size", "frame", "drives", "freq"]) $(key).replaceChildren();
    $("empty").hidden = false;
    $("results").hidden = true;
    status.textContent = labelled ? "Checking case…" : "Remeshing and checking each mark…";
    try {
      const body = await api<Body>(path, { method: "POST" });
      if (token !== generation) return;
      const { sources } = body;
      const observation = body.case.observation;
      const mb = body.matrix_bytes / 1e6;
      $("size").textContent =
        `${body.unknowns.toLocaleString()} triangles · ${mb.toFixed(1)} MB per dense matrix · longest edge ${Math.max(...Object.values(body.max_edges_mm)).toFixed(1)} mm`;
      $("frame").textContent =
        `Origin (${observation.origin_mm.map((v) => +v.toFixed(2)).join(", ")}) mm · front ${observation.front} · up ${observation.up}`;
      link.href = base + "/case?tier=" + tier;
      view = preview($("view"), body);
      const ghost = $<HTMLInputElement>("ghost");
      ghost.onchange = () => view?.ghost(ghost.checked);
      view.ghost(ghost.checked);
      $("reset").onclick = view.reset;
      for (const key of ["left", "right"]) select(key).replaceChildren(...sources.map((s) => new Option(s.id, s.id)));
      select("right").selectedIndex = sources.length > 1 ? 1 : 0;
      for (const option of Array.from(select("metric").options).slice(3)) option.disabled = sources.length < 2;
      const unitProgram = () => program(sources, Object.fromEntries(sources.map((s) => [s.id, [1, 0] as Complex])));
      const controls = (drives ??= unitProgram());
      const effective = () =>
        solo === null ? controls : Object.fromEntries(sources.map((s) => [s.id, { ...controls[s.id], muted: s.id !== solo }]));
      let result: Basis | undefined;
      const redraw = () => plot(result?.rows ?? [], sources, effective());
      for (const key of ["distance", "plane", "metric", "map-range", "freq", "left", "right", "coherence", "crossphase"])
        $(key).onchange = redraw;
      const renderDrives = () => {
        const table = $("drives");
        table.replaceChildren();
        sources.forEach((source, i) => {
          const d = controls[source.id];
          const tr = document.createElement("tr");
          const name = tr.insertCell();
          name.textContent = name.title = source.id;
          if (d.filter && Object.keys(d.filter).length) name.textContent += " · filtered";
          name.style.color = colors[i % colors.length];
          tr.insertCell().textContent = (1e4 * source.area_m2).toFixed(2);
          for (const [key, value, min, max] of [
            ["input", d.input[0], 0, 10000],
            ["gain", d.gain, -300, 120],
            ["phaseDeg", d.phaseDeg ?? 0, -36000, 36000],
            ["delayMs", d.delayMs, -10000, 10000],
          ] as const) {
            const input = document.createElement("input");
            input.type = "number";
            input.step = "any";
            input.min = String(min);
            input.max = String(max);
            input.value = String(value);
            input.required = true;
            input.setAttribute("aria-label", source.id + " " + key);
            input.oninput = () => {
              if (!input.validity.valid) return;
              if (key === "input") d.input = [input.valueAsNumber, 0];
              else d[key] = input.valueAsNumber;
              redraw();
            };
            input.onchange = () => {
              if (!input.validity.valid) input.value = String(key === "input" ? d.input[0] : (d[key] ?? 0));
            };
            tr.insertCell().append(input);
          }
          for (const key of ["inverted", "muted", "solo"] as const) {
            const check = document.createElement("input");
            check.type = "checkbox";
            check.checked = key === "solo" ? solo === source.id : !!d[key];
            check.disabled = key === "muted" && solo !== null;
            check.setAttribute("aria-label", source.id + " " + key);
            check.onchange = () => {
              if (key === "solo") {
                solo = check.checked ? source.id : null;
                renderDrives();
              } else d[key] = check.checked;
              redraw();
            };
            tr.insertCell().append(check);
          }
          table.append(tr);
        });
      };
      renderDrives();
      save.disabled = unit.disabled = restore.disabled = false;
      const file = $<HTMLInputElement>("drive-file");
      restore.onclick = () => file.click();
      file.onchange = async () => {
        const selected = file.files?.[0];
        file.value = "";
        if (!selected) return;
        try {
          const json = JSON.parse(await selected.text());
          const restored = await api<Program>("/api/multi/drives", {
            json: { ids: sources.map((s) => s.id), drives: json },
          });
          if (token !== generation) return;
          for (const s of sources) {
            const d = restored[s.id];
            if (d.filter) d.filter = Object.fromEntries(Object.entries(d.filter).map(([hz, pair]) => [Number(hz), pair]));
            controls[s.id] = d;
          }
          solo = null;
          renderDrives();
          redraw();
          $("drive-note").textContent = "Loaded " + selected.name;
        } catch (e) {
          if (token === generation) $("drive-note").textContent = String(e);
        }
      };
      unit.onclick = () => {
        for (const [key, d] of Object.entries(unitProgram())) controls[key] = d;
        $("drive-note").textContent = "";
        solo = null;
        renderDrives();
        redraw();
      };
      save.onclick = () => download("drives.json", effective());
      fields.onclick = () => download("fields.json", { ...result, drives: effective() });
      solve.disabled = mb > 1024;
      status.textContent = solve.disabled
        ? "Exceeds the Studio limit of 1024 MB per matrix. Choose a coarser mesh or export for a budgeted native run."
        : "";
      solve.onclick = async () => {
        const hz = [
          ...new Set(
            $<HTMLInputElement>("hz")
              .value.trim()
              .split(/[,\s]+/)
              .map(Number),
          ),
        ].sort((a, b) => a - b);
        if (hz.some((f) => !Number.isFinite(f) || f <= 0) || hz.length > 256) {
          status.textContent = "Enter up to 256 positive frequencies separated by commas or spaces.";
          return;
        }
        let stopped = false;
        stop.hidden = false;
        stop.disabled = false;
        stop.onclick = () => {
          stopped = true;
          stop.disabled = true;
        };
        solve.disabled = fields.disabled = true;
        result = undefined;
        frequencies.replaceChildren();
        redraw();
        try {
          for (const f of hz) {
            status.textContent = `Solving ${f} Hz · ${frequencies.length + 1} of ${hz.length}…`;
            const data = await api<Basis>(path + "&hz=" + f, { method: "POST" });
            if (token !== generation) return;
            if (result) result.rows.push(data.rows[0]);
            else result = data;
            frequencies.add(new Option(f + " Hz", String(f)));
            fields.disabled = false;
            redraw();
            if (stopped) break;
          }
          status.textContent = `${frequencies.length} frequencies ready · ${sources.length} independent drives.`;
        } catch (e) {
          status.textContent = String(e);
        } finally {
          if (token === generation) {
            solve.disabled = false;
            stop.hidden = true;
          }
        }
      };
    } catch (e) {
      if (token === generation) status.textContent = String(e);
    }
  };
  select("tier").onchange = load;
  void load();
}
