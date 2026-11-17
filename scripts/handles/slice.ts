// ASCII cross-section of a handle at x = sx (y across, z up): quick look at incuts and lips.
//   cd web && npx vite-node --root .. ../scripts/handles/slice.ts jug '{"rock":"river","depth":0.9}'
//   cd web && npx vite-node --root .. ../scripts/handles/slice.ts x '{"from":"smooth:44","undercut":0.6}'
import { buildHandle } from "../../web/src/handles/sdf";
import { defaults, normalize, withLithology } from "../../web/src/handles/params";
const argv = process.argv.slice(2).filter((a) => a !== "--");
const arch = (argv[0] ?? "jug") as any;
const extra = JSON.parse(argv[1] ?? "{}");
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
let p = defaults(arch, extra.seed ?? 1);
// {"from": "smooth:44"} starts from design 44 of examples/handles/smooth.json (or of
// runs/handles/smooth/designs.json); {"from": "path/to/designs.json:44"} from any file.
if (extra.from) {
  const at = String(extra.from).lastIndexOf(":");
  const [src, idx] = [String(extra.from).slice(0, at), String(extra.from).slice(at + 1)];
  const root = fileURLToPath(new URL("../..", import.meta.url));
  const file = src.endsWith(".json") ? path.resolve(src) : [path.join(root, "examples/handles", `${src}.json`), path.join(root, "runs/handles", src, "designs.json")].find((f) => existsSync(f))!;
  const all = JSON.parse(readFileSync(file, "utf8")).designs;
  p = normalize(all.find((d: { index: number; slug: string }) => String(d.index) === idx || d.slug.startsWith(idx)).params);
  delete extra.from;
}
if (extra.rock) p = withLithology(p, extra.rock);
p = normalize({ ...p, ...extra });
const b = buildHandle(p, { minFeature: 2 });
const x = Number(extra.sx ?? 0);
for (let z = p.height * 1.25; z >= -1; z -= 2.5) {
  let s = "";
  for (let y = -p.width * 0.75; y <= p.width * 0.75; y += 1.5) s += b.field(x, y, z) < 0 ? "#" : ".";
  console.log(z.toFixed(0).padStart(4), s);
}
console.log("      y → (up the wall); z ↑ (out of the wall)", b.warnings, b.undercling, b.bolts.map((x) => [+x.y.toFixed(1), +x.seat.toFixed(1)]));
