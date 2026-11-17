// Count connected pieces in each STL of a batch (welded by position).
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
const dir = path.resolve(process.argv.slice(2).find((a) => a !== "--") ?? "../runs/handles/sheet");
for (const f of readdirSync(dir).filter((x) => x.endsWith(".stl")).sort()) {
  const buf = readFileSync(path.join(dir, f));
  const n = buf.readUInt32LE(80);
  const id = new Map<string, number>();
  const tri: number[] = [];
  for (let t = 0; t < n; t++)
    for (let v = 0; v < 3; v++) {
      const o = 84 + t * 50 + 12 + v * 12;
      const k = `${buf.readFloatLE(o)},${buf.readFloatLE(o + 4)},${buf.readFloatLE(o + 8)}`;
      if (!id.has(k)) id.set(k, id.size);
      tri.push(id.get(k)!);
    }
  const parent = Int32Array.from({ length: id.size }, (_, i) => i);
  const find = (a: number): number => (parent[a] === a ? a : (parent[a] = find(parent[a])));
  for (let t = 0; t < tri.length; t += 3) {
    parent[find(tri[t + 1])] = find(tri[t]);
    parent[find(tri[t + 2])] = find(tri[t]);
  }
  const sizes = new Map<number, number>();
  for (let t = 0; t < tri.length; t += 3) sizes.set(find(tri[t]), (sizes.get(find(tri[t])) ?? 0) + 1);
  if (sizes.size > 1) console.log(f, [...sizes.values()].sort((a, b) => b - a).slice(0, 5));
}
