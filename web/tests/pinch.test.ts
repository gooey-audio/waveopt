import { describe, expect, it } from "vitest";
import { getField, GROUPS, PINCH_DEFAULTS, setField, type Design, type Field } from "../src/params";

const fields = GROUPS.find(g => g.id === "pinch")!.fields;
const field = (key: string) => fields.find(f => f.path === `pinch.${key}`)! as Field;

describe("throat pinch controls", () => {
  it("read defaults from a design that has no pinch, without adding one", () => {
    const d: Design = {};
    for (const [key, v] of Object.entries(PINCH_DEFAULTS)) expect(getField(d, field(key))).toBe(v);
    expect(d).toEqual({});
  });

  it("show the shape controls only when enabled", () => {
    const d: Design = {};
    expect(fields.filter(f => f.when?.(d) ?? true).map(f => f.path)).toEqual(["pinch.enabled"]);
    setField(d, field("enabled"), true);
    expect(d.pinch).toEqual({ ...PINCH_DEFAULTS, enabled: true });
    expect(fields.every(f => f.when?.(d) ?? true)).toBe(true);
  });

  it("keep the fade-out after the deepest point", () => {
    const d: Design = { pinch: { ...PINCH_DEFAULTS, enabled: true } };
    setField(d, field("position"), 0.8);
    expect(d.pinch.release).toBeCloseTo(0.85);
    setField(d, field("release"), 0.3);
    expect(d.pinch.position).toBeCloseTo(0.25);
    setField(d, field("release"), 0.1);
    expect(d.pinch.release - d.pinch.position).toBeGreaterThanOrEqual(0.05 - 1e-9);
  });
});
