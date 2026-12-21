import { BoxSketch } from "./box_sketch";
import type { Design } from "./params";
import type { Row } from "./presets";
import { fmtSize } from "./units";

export interface RefInfo {
  id: string;
  name: string;
  available: boolean;
  description: string;
  author?: string;
  license?: string;
  imported?: boolean;
}

let scores: Promise<Map<string, Row>> | undefined;

async function loadScores() {
  const response = await fetch("/presets/scores.json");
  if (!response.ok) throw new Error(response.statusText);
  const data: { presets: Row[] } = await response.json();
  return new Map(data.presets.map(row => [row.name, row]));
}

export function showPresets(designs: Design[], references: RefInfo[], select: (design: Design) => void) {
  const dialog = document.querySelector<HTMLDialogElement>("#preset-dialog")!;
  const search = dialog.querySelector<HTMLInputElement>("#preset-search")!;
  const list = dialog.querySelector<HTMLElement>("#preset-list")!;
  const status = dialog.querySelector<HTMLElement>("#preset-status")!;
  const enclosure = designs[0].kind === "enclosure";
  dialog.querySelector("#preset-title")!.textContent = enclosure ? "Enclosure presets" : "Waveguide presets";
  dialog.querySelector<HTMLButtonElement>("#preset-close")!.onclick = () => dialog.close();
  search.value = "";
  list.replaceChildren();

  const groups: { heading?: HTMLElement; cards: HTMLButtonElement[] }[] = [];
  function group(label?: string) {
    const heading = label ? document.createElement("h3") : undefined;
    if (heading && label) {
      heading.textContent = label;
      list.append(heading);
    }
    const cards: HTMLButtonElement[] = [];
    groups.push({ heading, cards });
    return (design: Design) => {
      const button = document.createElement("button");
      button.className = "preset-card";
      button.dataset.keywords = design.name.toLowerCase();
      const name = document.createElement("strong");
      name.textContent = design.name;
      const caption = document.createElement("span");
      button.append(name, caption);
      button.onclick = () => {
        dialog.close();
        select(design);
      };
      list.append(button);
      cards.push(button);
      return { button, caption };
    };
  }

  const add = group();
  const items = designs.map(d => {
    const { button, caption } = add(d);
    if (enclosure) {
      button.prepend(BoxSketch.thumbnail(d));
      caption.textContent = fmtSize([d.cabinet.width, d.cabinet.height, d.cabinet.depth]);
    } else {
      const img = new Image();
      img.alt = "";
      img.onerror = () => img.hidden = true;
      button.prepend(img);
      button.dataset.keywords += " " + [d.rim.shape, d.print.driver.kind, d.mount.mode].join(" ").replaceAll("_", " ");
    }
    return { name: d.name, button, caption };
  });

  for (const imported of [false, true]) {
    const refs = references.filter(r => !!r.imported === imported);
    if (!refs.length) continue;
    const addReference = group(imported ? "Imported meshes" : "References");
    for (const r of refs) {
      const { button, caption } = addReference({ reference: r.id, name: r.name });
      caption.textContent = r.description;
      button.title = [r.description, r.author && `by ${r.author}`, r.license].filter(Boolean).join("\n");
    }
  }

  let note = enclosure ? "" : "Loading saved BEM scores…";
  function filter(resetScroll = false) {
    const words = search.value.trim().toLowerCase().split(/\s+/);
    let count = 0;
    for (const { heading, cards } of groups) {
      const before = count;
      for (const card of cards) {
        const text = card.dataset.keywords!;
        card.hidden = !words.every(word => text.includes(word));
        if (!card.hidden) count++;
      }
      if (heading) heading.hidden = before === count;
    }
    status.textContent = count ? [`${count} design${count === 1 ? "" : "s"}`, note].filter(Boolean).join(" · ") : "No matching designs. Try another search.";
    if (resetScroll) list.scrollTop = 0;
  }
  search.oninput = () => filter(true);
  filter(true);
  dialog.showModal();

  if (enclosure) return;
  // Keep selection available even if the optional score file is slow or unavailable.
  scores ??= loadScores().catch(error => {
    scores = undefined;
    throw error;
  });
  scores.then(rows => {
    if (!list.contains(items[0].button)) return;
    for (const { name, button, caption } of items) {
      const row = rows.get(name);
      if (row?.thumb) button.querySelector("img")!.src = `/presets/${row.thumb}`;
      const solve = row?.full;
      caption.textContent = solve && Number.isFinite(solve.score)
        ? `BEM ${solve.score.toFixed(1)} · ${solve.verdict}`
        : "No saved BEM score";
    }
    note = "Full BEM scores out of 100";
    filter();
  }, () => {
    if (!list.contains(items[0].button)) return;
    note = "Previews and scores unavailable";
    filter();
  });
}
