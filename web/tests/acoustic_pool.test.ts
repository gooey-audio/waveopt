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
  const secondResult = vi.fn();
  const second = solveFrequencies({problem:"second",unknowns:4,freqs:[500],onResult:secondResult,signal:new AbortController().signal});
  ctl.abort(); await rejected;
  staleHandler({data:{job:worker.sent[0].job,type:"result",json:"obsolete"}});
  expect(received).not.toHaveBeenCalled(); expect(worker.terminated).toBe(true);
  await Promise.resolve(); await Promise.resolve();
  const next = FakeWorker.instances[1]; next.emit("prepared"); next.emit("result",{json:"valid"});
  await second; expect(secondResult).toHaveBeenCalledExactlyOnceWith("valid");
  expect(next.terminated).toBe(false);
});
it("does no solver work for a pre-cancelled queued preparation", async () => {
  const { solveFrequencies, Cancelled } = await import("../src/bem/pool");
  const ctl = new AbortController(); ctl.abort();
  await expect(solveFrequencies({problem:"none",unknowns:4,freqs:[400],onResult:vi.fn(),signal:ctl.signal})).rejects.toBeInstanceOf(Cancelled);
  expect(FakeWorker.instances).toHaveLength(0);
});
