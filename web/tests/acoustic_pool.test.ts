import { afterEach, beforeEach, expect, it, vi } from "vitest";

class FakeWorker {
  static instances: FakeWorker[] = [];
  onmessage: ((event: any) => void) | null = null;
  onerror: ((event: any) => void) | null = null;
  sent: any[] = [];
  terminated = false;
  constructor() { FakeWorker.instances.push(this); }
  postMessage(message: any) { this.sent.push(message); }
  terminate() { this.terminated = true; }
  emit(type: string, payload = {}) { this.onmessage?.({data:{type,job:this.sent[0].job,...payload}}); }
}
beforeEach(() => { vi.resetModules(); FakeWorker.instances=[]; vi.stubGlobal("Worker",FakeWorker); vi.stubGlobal("navigator",{hardwareConcurrency:2}); });
afterEach(() => vi.unstubAllGlobals());
it("drops obsolete worker outputs on cancellation and starts a queued job safely", async () => {
  const { solveFrequencies, Cancelled } = await import("../src/bem/pool");
  const ctl = new AbortController(), received = vi.fn();
  const first = solveFrequencies({problem:"first",unknowns:4,freqs:[400,1000],onResult:received,signal:ctl.signal});
  const rejected = expect(first).rejects.toBeInstanceOf(Cancelled);
  await Promise.resolve();
  const worker = FakeWorker.instances[0]; worker.emit("prepared");
  const staleHandler = worker.onmessage!;
  const secondResult = vi.fn(), onStart = vi.fn(), onWorkers = vi.fn();
  const second = solveFrequencies({problem:"second",unknowns:4,freqs:[500],onResult:secondResult,onStart,onWorkers,signal:new AbortController().signal});
  expect(onWorkers).not.toHaveBeenCalled(); // still queued
  ctl.abort(); await rejected;
  staleHandler({data:{job:worker.sent[0].job,type:"result",json:"obsolete"}});
  expect(received).not.toHaveBeenCalled(); expect(worker.terminated).toBe(true);
  await Promise.resolve(); await Promise.resolve();
  const next = FakeWorker.instances[1]; expect(onWorkers).toHaveBeenCalledExactlyOnceWith(1); expect(onStart).not.toHaveBeenCalled();
  next.emit("prepared"); expect(onStart).toHaveBeenCalledExactlyOnceWith(500);
  next.emit("result",{json:"valid",freq:500});
  await second; expect(secondResult).toHaveBeenCalledExactlyOnceWith("valid",500);
  expect(next.terminated).toBe(false);
});
it("does no solver work for a pre-cancelled queued preparation", async () => {
  const { solveFrequencies, Cancelled } = await import("../src/bem/pool");
  const ctl = new AbortController(); ctl.abort();
  await expect(solveFrequencies({problem:"none",unknowns:4,freqs:[400],onResult:vi.fn(),signal:ctl.signal})).rejects.toBeInstanceOf(Cancelled);
  expect(FakeWorker.instances).toHaveLength(0);
});
it("sizes the pool from device memory and drops workers with large heaps", async () => {
  const { solveFrequencies, workerBytes, workerCount } = await import("../src/bem/pool");
  const workers = (deviceMemory: number | undefined, unknowns: number) => {
    vi.stubGlobal("navigator", { hardwareConcurrency: 12, deviceMemory });
    return workerCount(unknowns, 32);
  };
  // Mesh scales 1, 0.5 and 0.35 of the default design on the Full tier.
  expect([1508, 5876, 11840].map((n) => workers(undefined, n))).toEqual([6, 4, 1]);
  expect([1508, 5876, 11840].map((n) => workers(8, n))).toEqual([6, 6, 2]);
  expect(workers(16, 11840)).toBe(4);
  expect(workers(2, 11840)).toBe(1);

  const run = async (unknowns: number) => {
    const done = solveFrequencies({ problem: "", unknowns, freqs: [500], onResult: vi.fn(), signal: new AbortController().signal });
    await Promise.resolve(); await Promise.resolve();
    const w = FakeWorker.instances.at(-1)!;
    const job = w.sent.at(-1).job;
    w.onmessage!({ data: { type: "prepared", job } });
    w.onmessage!({ data: { type: "result", job, json: "", freq: 500 } });
    await done;
    return w;
  };
  const small = await run(500);
  expect(small.terminated).toBe(false);
  expect(await run(5000)).toBe(small); // the idle worker is reused, then dropped
  expect(small.terminated).toBe(true);
  expect(await run(500)).not.toBe(small);
  expect(workerBytes(5876)).toBeGreaterThan(8 * 5876 ** 2);
});
