import { requireAcousticFieldAccess } from "../src/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { prepareField } from "../src/bem/prepare";
import { solveFrequencies } from "../src/bem/pool";
import { bem_problem } from "../src/pkg/horn_wasm";
import type { FieldRun } from "../src/bem/visualization";

vi.mock("../src/server", () => ({ requireAcousticFieldAccess: vi.fn().mockResolvedValue(undefined) }));
vi.mock("../src/pkg/horn_wasm", () => ({ bem_problem: vi.fn() }));
vi.mock("../src/bem/pool", () => ({
  Cancelled: class extends Error {}, WORKER_MATRIX_LIMIT: 3e9, solveFrequencies: vi.fn(),
}));
const run: FieldRun = { design: { name: "snapshot" }, tier: "quick", meshScale: .75, frequencies: [400, 1000] };
const body = { depth: 20, throat_radius: 5, sizing: {}, summary: { max_edge_mm_by_tag: { 1: 20 } }, mesh: {
  vertices: [[0,0,0],[20,0,20],[0,20,20],[0,0,20]], triangles: [[0,2,1],[0,1,3],[0,3,2],[1,2,3]], tags: [1,1,1,1], symmetry: "off",
} };
beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(bem_problem).mockReturnValue(JSON.stringify(body));
  vi.mocked(solveFrequencies).mockImplementation(async (job) => {
    const p = JSON.parse(job.problem);
    for (const f of job.freqs.toReversed()) job.onResult(JSON.stringify({ frequency_hz: f,
      pressure_at_points: p.observation_points.map(() => [3,4]), surface_pressure: body.mesh.triangles.map(() => [6,8]), impedance_by_tag: { 2:[1,0] },
    }));
  });
});

describe("dedicated acoustic preparation", () => {
  it("solves the complete selected sweep, sorts completion order and preserves the analyzed run", async () => {
    const progress = vi.fn();
    const data = await prepareField(run, new AbortController().signal, progress);
    expect(bem_problem).toHaveBeenCalledWith(JSON.stringify(run.design), "quick", .75);
    expect(solveFrequencies).toHaveBeenCalledTimes(1);
    expect(vi.mocked(solveFrequencies).mock.calls[0][0].freqs).toEqual(run.frequencies);
    expect(data.frames.map((f)=>f.frequency)).toEqual([400,1000]);
    expect(data.run).toEqual(run); expect(data.run).not.toBe(run);
    expect(data.peak).toBe(10);
    expect(data.slices.map((s)=>s.plane)).toEqual(["xz","yz"]);
    expect(progress).toHaveBeenLastCalledWith(2,2,expect.stringContaining("2/2 frequencies"));
  });
  it("honors cancellation before meshing and discards results after cancellation", async () => {
    const ctl = new AbortController(); ctl.abort();
    await expect(prepareField(run,ctl.signal,vi.fn())).rejects.toThrow();
    expect(bem_problem).not.toHaveBeenCalled();
    const active = new AbortController();
    vi.mocked(solveFrequencies).mockImplementation(async (job) => { active.abort(); job.onResult("{}"); });
    await expect(prepareField(run,active.signal,vi.fn())).rejects.toThrow();
  });
  it("refuses preparation before meshing when authorization fails", async () => {
    vi.mocked(requireAcousticFieldAccess).mockRejectedValueOnce(new Error("not available"));
    await expect(prepareField(run,new AbortController().signal,vi.fn())).rejects.toThrow("not available");
    expect(bem_problem).not.toHaveBeenCalled();
    expect(solveFrequencies).not.toHaveBeenCalled();
  });
  it("propagates failures for retry and refuses unsupported designs", async () => {
    vi.mocked(solveFrequencies).mockRejectedValueOnce(new Error("worker failed"));
    await expect(prepareField(run,new AbortController().signal,vi.fn())).rejects.toThrow("worker failed");
    await expect(prepareField(run,new AbortController().signal,vi.fn())).resolves.toHaveProperty("frames");
    await expect(prepareField({...run,design:{reference:"import"}},new AbortController().signal,vi.fn())).rejects.toThrow(/parametric/);
    await expect(prepareField({...run,frequencies:[]},new AbortController().signal,vi.fn())).rejects.toThrow(/Invalid/);
  });
});
