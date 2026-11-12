// Contact sheets: render a list of designs as tiles, and compose them into
// one captioned PNG (the headless output, and Export PNG in the browser).

import type { StyleGenome } from "./genome";
import { caption, sizeLabel, tileId } from "./sample";
import { TileRenderer, trueRadiusFor, type Scale, type TileOpts } from "./stage";
import type { BuildOpts } from "./build";

export interface SheetRender {
  tiles: HTMLCanvasElement[];
  trueRadius: number;
}

/** Render every design; `onTile` fires as each finishes (yielding to the page between tiles). */
export async function renderTiles(gs: StyleGenome[], size: number, scale: Scale, onTile?: (i: number, c: HTMLCanvasElement) => void, build: BuildOpts = {}, isStale?: () => boolean): Promise<SheetRender> {
  const r = new TileRenderer(size);
  const trueRadius = trueRadiusFor(gs);
  const opts: TileOpts = { ...build, size, scale, trueRadius };
  const tiles: HTMLCanvasElement[] = [];
  for (let i = 0; i < gs.length; i++) {
    if (isStale?.()) break;
    const c = r.render(gs[i], opts);
    tiles.push(c);
    onTile?.(i, c);
    await new Promise((res) => setTimeout(res, 0));
  }
  r.stage.renderer.dispose();
  return { tiles, trueRadius };
}

export interface ComposeOpts {
  cols?: number;
  title?: string;
  subtitle?: string;
}

/** One PNG of the whole sheet: tiles in a grid, each with its id, name, caption and size. */
export function composeSheet(tiles: HTMLCanvasElement[], gs: StyleGenome[], o: ComposeOpts = {}): HTMLCanvasElement {
  const n = tiles.length;
  const size = tiles[0]?.width ?? 320;
  const cols = o.cols ?? Math.min(n, Math.ceil(Math.sqrt(n * 1.5)));
  const rows = Math.ceil(n / cols);
  const pad = 10;
  const cap = 44;
  const head = o.title ? 56 : 0;
  const c = document.createElement("canvas");
  c.width = pad + cols * (size + pad);
  c.height = head + pad + rows * (size + cap + pad);
  const ctx = c.getContext("2d")!;
  ctx.fillStyle = "#151514";
  ctx.fillRect(0, 0, c.width, c.height);
  if (o.title) {
    ctx.fillStyle = "#ffffff";
    ctx.font = "600 20px system-ui, -apple-system, sans-serif";
    ctx.fillText(o.title, pad + 4, 30);
    ctx.fillStyle = "#898781";
    ctx.font = "13px system-ui, -apple-system, sans-serif";
    ctx.fillText(o.subtitle ?? "", pad + 4, 48);
  }
  tiles.forEach((t, i) => {
    const x = pad + (i % cols) * (size + pad);
    const y = head + pad + Math.floor(i / cols) * (size + cap + pad);
    ctx.drawImage(t, x, y);
    const g = gs[i];
    ctx.fillStyle = "#ffffff";
    ctx.font = "600 12px system-ui, -apple-system, sans-serif";
    ctx.fillText(`${g.name}`, x + 2, y + size + 16);
    const idW = ctx.measureText(g.name).width;
    ctx.fillStyle = "#898781";
    ctx.font = "11px ui-monospace, Menlo, monospace";
    ctx.fillText(`#${tileId(g)}  ${sizeLabel(g)}`, x + idW + 10, y + size + 16);
    ctx.fillStyle = "#c3c2b7";
    ctx.font = "11px system-ui, -apple-system, sans-serif";
    ctx.fillText(clip(ctx, caption(g), size - 4), x + 2, y + size + 33);
  });
  return c;
}

function clip(ctx: CanvasRenderingContext2D, s: string, w: number): string {
  if (ctx.measureText(s).width <= w) return s;
  while (s.length > 4 && ctx.measureText(s + "…").width > w) s = s.slice(0, -1);
  return s + "…";
}
