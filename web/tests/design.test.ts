// The /design generator: seeded sampling, the repair rules, diversity of a
// contact sheet and that every sampled genome builds finite geometry.

import * as THREE from "three";
import { describe, expect, it } from "vitest";
import { build, dispose } from "../src/design/build";
import { active, CATALOG } from "../src/design/catalog";
import { getPath, isFlatFront, isLocked, type StyleGenome } from "../src/design/genome";
import { crossover, distance, diverseSheet, mutate, sample } from "../src/design/sample";
import { innerVolumeL, layout } from "../src/design/shape";

const SEEDS = Array.from({ length: 400 }, (_, i) => 1000 + i * 7919);

function finiteGroup(g: THREE.Object3D): { tris: number; ok: boolean } {
  let tris = 0;
  let ok = true;
  g.traverse((o) => {
    const m = o as THREE.Mesh;
    if (!m.isMesh) return;
    const p = m.geometry.getAttribute("position");
    for (let i = 0; i < p.array.length; i++) if (!Number.isFinite(p.array[i])) ok = false;
    tris += (m.geometry.index?.count ?? p.count) / 3;
  });
  return { tris, ok };
}

describe("design sampling", () => {
  it("is deterministic per seed", () => {
    expect(sample(42, 0.5)).toEqual(sample(42, 0.5));
    expect(sample(42, 0.5)).not.toEqual(sample(43, 0.5));
  });

  it("keeps every gene in range and repairs the constraints", () => {
    for (const w of [0, 0.5, 1])
      for (const s of SEEDS.slice(0, 200)) {
        const g = sample(s, w);
        for (const gene of CATALOG) {
          if (gene.kind !== "range" || !active(gene, g)) continue;
          const v = getPath(g, gene.path);
          expect(v, `${gene.path} seed ${s}`).toBeGreaterThanOrEqual(gene.min - 1e-9);
          expect(v, `${gene.path} seed ${s}`).toBeLessThanOrEqual(gene.max + 1e-9);
        }
        if (!isFlatFront(g)) expect(g.baffle.kind).toBe("none");
        if (g.port.kind === "plinth") expect(["plinth", "spikes", "pucks", "balls", "outrigger"]).toContain(g.support.kind);
        if (g.layout.arrangement === "coax") expect(g.waveguide.mount).toBe("none");
        if (g.form.archetype === "sphere") expect(g.form.width).toBe(g.form.height);
      }
  });

  it("fits the drivers on the baffle for nearly every seed", () => {
    const bad = SEEDS.map((s) => sample(s, 0.6)).filter((g) => !layout(g).fits);
    expect(bad.length / SEEDS.length).toBeLessThan(0.03);
  });

  it("builds finite, non-empty geometry for every seed", () => {
    for (const s of SEEDS) {
      const g = sample(s, (s % 5) / 4);
      const b = build(g, { textures: false });
      const f = finiteGroup(b.group);
      expect(f.ok, `seed ${s}`).toBe(true);
      expect(f.tris, `seed ${s}`).toBeGreaterThan(500);
      expect(b.box.isEmpty()).toBe(false);
      expect(b.box.min.y).toBeGreaterThan(-1);
      dispose(b.group);
    }
  });

  it("has a plausible inner volume", () => {
    const g = sample(7, 0);
    const v = innerVolumeL(g);
    const box = ((g.form.width - 36) * (g.form.height - 36) * (g.form.depth - 36)) / 1e6;
    expect(v).toBeGreaterThan(0.5 * box);
    expect(v).toBeLessThan(1.05 * box);
  });
});

describe("variation", () => {
  it("mutation and crossover keep locked genes", () => {
    const base: StyleGenome = { ...sample(5, 0.3), locks: ["form.width", "form.height", "materials.*"] };
    for (let i = 0; i < 50; i++) {
      const m = mutate(base, 100 + i, 0.9, 1);
      expect(m.form.width).toBe(base.form.width);
      expect(m.form.height).toBe(base.form.height);
      expect(m.materials).toEqual(base.materials);
      const x = crossover(base, sample(200 + i, 1), 300 + i);
      expect(x.form.width).toBe(base.form.width);
      expect(x.materials).toEqual(base.materials);
    }
    expect(isLocked(base, "materials.body")).toBe(true);
  });

  it("a contact sheet is diverse", () => {
    const sheet = diverseSheet({ n: 24, seed: 9, wildness: 0.5 });
    expect(sheet.length).toBe(24);
    let minNN = Infinity;
    for (const a of sheet) minNN = Math.min(minNN, Math.min(...sheet.filter((b) => b !== a).map((b) => distance(a, b))));
    expect(minNN).toBeGreaterThan(0.12);
    const forms = new Set(sheet.map((g) => g.form.archetype));
    expect(forms.size).toBeGreaterThanOrEqual(6);
  });

  it("breeding keeps the parents first", () => {
    const p = [sample(1, 0.4), sample(2, 0.4)];
    const kids = diverseSheet({ n: 12, seed: 3, wildness: 0.3, parents: p });
    expect(kids.slice(0, 2)).toEqual(p);
    expect(kids.length).toBe(12);
  });
});
