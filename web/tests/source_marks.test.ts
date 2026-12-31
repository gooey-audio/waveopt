import { describe, expect, it } from "vitest";
import { driverSettings } from "../src/bem/setup";
import { choose, defaultFires, dot, sourceField, studioAxes, surfaceInfo, toggle, type MeshSurvey, type SurveyHole, type Vec3 } from "../src/source_marks";

const hole = (over: Partial<SurveyHole>): SurveyHole => ({ id: 0, kind: "bore", diameter_mm: 25, area_mm2: 490, centre: [0, 0, 0], normal: [0, 0, -1], rim: [], cap: [], ...over });
const Z: Vec3 = [0, 0, 1];
const MIDDLE: Vec3 = [0, 0, 40];

describe("source marks", () => {
  it("turns every mouth direction to +Z without mirroring", () => {
    const cross = (a: Vec3, b: Vec3): Vec3 => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
    const mouths: Record<string, Vec3> = { "+z": [0, 0, 1], "-z": [0, 0, -1], "+y": [0, 1, 0], "-y": [0, -1, 0], "+x": [1, 0, 0], "-x": [-1, 0, 0] };
    for (const [name, dir] of Object.entries(mouths))
      for (const rotate of [false, true]) {
        const [x, y, z] = studioAxes(name, rotate);
        expect(z).toEqual(dir);
        expect(dot(cross(x, y), z)).toBe(1);
      }
    // 90° about the axis: what was along X points up.
    expect(studioAxes("+z", true)[1]).toEqual([1, 0, 0]);
  });

  it("fires a throat into the horn, a woofer out of the box and a side entry inwards", () => {
    expect(defaultFires(hole({}), Z, MIDDLE)).toBe("in");
    expect(defaultFires(hole({ normal: [0, 0, 1], centre: [0, 50, 80] }), Z, MIDDLE)).toBe("out");
    // Both ends of one entry fire towards the axis.
    expect(defaultFires(hole({ normal: [0.8, 0, -0.6], centre: [56, 0, 40] }), Z, MIDDLE)).toBe("in");
    expect(defaultFires(hole({ normal: [-0.76, 0, 0.64], centre: [46, 0, 40] }), Z, MIDDLE)).toBe("out");
  });

  it("picks the smallest thing under the cursor", () => {
    const mouth = { kind: "hole" as const, id: 0, area: 20000, distance: 100 };
    const throat = { kind: "hole" as const, id: 1, area: 500, distance: 180 };
    const wall = { kind: "surface" as const, id: 0, area: 30000, distance: 150 };
    expect(choose([mouth, throat])).toBe(throat);
    expect(choose([wall, mouth])).toBe(mouth);
    expect(choose([wall])).toBe(wall);
    expect(choose([])).toBeNull();
    // The two ends of one bore differ by a rounding error: the nearer wins.
    expect(choose([{ ...throat, id: 2, area: 499, distance: 200 }, throat])).toBe(throat);
  });

  it("writes the source field with a direction only where there is a choice", () => {
    const survey = { edge_angle: 25, holes: [hole({}), hole({ id: 1, kind: "open" })] } as unknown as MeshSurvey;
    let marks = toggle([], "hole", 0);
    marks = toggle(toggle(marks, "hole", 1), "surface", 4);
    expect(JSON.parse(sourceField(survey, marks, Z, MIDDLE, true)).independent).toBe(true);
    expect(JSON.parse(sourceField(survey, marks, Z, MIDDLE))).toEqual({
      edge_angle: 25,
      patches: [{ kind: "hole", id: 0, fires: "in" }, { kind: "hole", id: 1 }, { kind: "surface", id: 4 }],
    });
    expect(JSON.parse(sourceField(survey, [{ ...marks[0], flipped: true }], Z, MIDDLE)).patches[0].fires).toBe("out");
    expect(toggle(marks, "hole", 0).map((m) => m.id)).toEqual([1, 4]);
  });

  it("measures surfaces", () => {
    const info = surfaceInfo({ vertices: [[0, 0, 0], [2, 0, 0], [2, 2, 0], [0, 2, 0]], triangles: [[0, 1, 2], [0, 2, 3]], surfaces: [0, 0] } as unknown as MeshSurvey);
    expect(info).toEqual([{ area: 4, centre: [1, 1, 0], normal: [0, 0, 1] }]);
  });

  it("shows in the driver settings", () => {
    const info: any = { summary: { source_triangles: 60 }, throat_radius: 12.7, source: { area_mm2: 506, patches: [{ kind: "hole" }, { kind: "hole" }, { kind: "surface" }] } };
    const rows = Object.fromEntries(driverSettings({}, info));
    expect(rows.Source).toBe("Marked on the mesh · 2 holes + 1 surface");
    expect(rows["Equivalent diameter"]).toBeDefined();
    expect(Object.fromEntries(driverSettings({}, { ...info, source: undefined })).Source).toBe("Flat piston");
  });
});
