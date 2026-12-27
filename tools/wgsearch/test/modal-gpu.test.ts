// The GPU backend against fake sandboxes: scheduling, retries and cost, without Modal or a GPU.
import { expect, test } from "bun:test";

import { ModalGpuBackend, type GpuOptions } from "../src/modal-gpu.ts";
import type { EvalRecord, EvalRequest } from "../src/types.ts";

type Reply = Record<string, unknown> | "die" | "hang";

/** A Modal client whose lanes answer with `reply(design name, sandbox number)`. */
function fake(reply: (name: string, sandbox: number) => Reply, failStarts = 0) {
  const log = { sandboxes: 0, terminated: 0, lanes: 0, active: new Map<number, number>(), peak: new Map<number, number>(), solved: [] as string[] };
  const client = {
    sandboxes: {
      async create() {
        if (failStarts-- > 0) throw new Error("no GPU capacity");
        const n = ++log.sandboxes;
        const ends: (() => void)[] = [];
        return {
          async exec() {
            log.lanes++;
            let out!: ReadableStreamDefaultController<string>;
            let open = true;
            const end = () => {
              if (open) out.close();
              open = false;
            };
            ends.push(end);
            return {
              stdout: new ReadableStream<string>({ start: (c) => void (out = c) }),
              stderr: { readText: async () => "Error: the GPU failed" },
              wait: async () => 1,
              stdin: {
                async writeText(text: string) {
                  const { id, design } = JSON.parse(text);
                  log.active.set(n, (log.active.get(n) ?? 0) + 1);
                  log.peak.set(n, Math.max(log.peak.get(n) ?? 0, log.active.get(n)!));
                  await Bun.sleep(2);
                  log.active.set(n, log.active.get(n)! - 1);
                  const r = reply(design.name, n);
                  if (r === "hang" || !open) return;
                  if (r === "die") return end();
                  log.solved.push(design.name);
                  // Split across chunks, as a network stream may.
                  const row = JSON.stringify({ id, kind: "wg-evaluate", analysis: { score: 1, spl_h: [], spl_v: [] }, ...r }) + "\n";
                  out.enqueue(row.slice(0, 9));
                  out.enqueue(row.slice(9));
                },
              },
            };
          },
          async terminate() {
            log.terminated++;
            for (const e of ends) e();
          },
        };
      },
    },
  };
  return { client: client as any, log };
}

const source = { commit: "c", sourceId: "s", dirty: [] };
const jobs = (n: number, req: Partial<EvalRequest> = {}) => Array.from({ length: n }, (_, i) => ({ key: `k${i}`, req: { design: { name: `d${i}` }, tier: "full" as const, ...req } }));

async function solve(f: ReturnType<typeof fake>, js: ReturnType<typeof jobs>, o: Partial<GpuOptions> = {}) {
  const b = new ModalGpuBackend(f.client, {} as any, {} as any, { source, gpu: "A100", lanes: 2, log: () => {}, ...o });
  const out = new Map<string, EvalRecord | Error>();
  await b.run(js, (k, r) => {
    expect(out.has(k)).toBe(false); // one result per design
    out.set(k, r);
  });
  return { b, out };
}

test("lanes stay open across designs and batches, and sandboxes scale with the queue", async () => {
  const f = fake(() => ({}));
  const { b, out } = await solve(f, jobs(20), { maxContainers: 10 });
  expect(out.size).toBe(20);
  expect((out.get("k7") as EvalRecord).provenance.backend).toBe("modal-gpu");
  expect(f.log.sandboxes).toBe(3); // 20 designs, 2 lanes × 4 designs each
  expect(f.log.lanes).toBe(6);
  await b.run(jobs(4), () => {});
  expect(f.log.sandboxes).toBe(3);
  expect(f.log.terminated).toBe(0);
  const live = b.report();
  expect(live.solves).toBe(24);
  await b.close();
  expect(f.log.terminated).toBe(3);
});

test("a GPU failure replaces the sandbox and retries the design; a bad design is reported once", async () => {
  const f = fake((name, sandbox) => (name === "d3" && sandbox === 1 ? { error: "CUDA: device lost", infra: true } : name === "d1" ? { error: "invalid design" } : {}));
  const { b, out } = await solve(f, jobs(6), { maxContainers: 1 });
  expect(out.size).toBe(6);
  expect((out.get("k1") as Error).message).toBe("invalid design");
  expect(out.get("k3")).not.toBeInstanceOf(Error);
  expect(f.log.sandboxes).toBe(2);
  expect(b.report().infra_errors).toBe(1);
  await b.close();
});

test("a design that always kills or stalls the GPU fails alone", async () => {
  const f = fake((name) => (name === "d2" ? "die" : name === "d4" ? "hang" : {}));
  const { b, out } = await solve(f, jobs(6), { maxContainers: 1, retries: 1, timeoutS: 0.05 });
  expect(out.size).toBe(6);
  expect((out.get("k2") as Error).message).toContain("exit code 1: the GPU failed");
  expect([...out].filter(([, r]) => r instanceof Error).map(([k]) => k).sort()).toEqual(["k2", "k4"]);
  await b.close();
});

test("fine meshes get a GPU to themselves", async () => {
  const f = fake(() => ({}));
  const { b } = await solve(f, jobs(6, { scale: 0.2 }), { maxContainers: 1 });
  expect(f.log.peak.get(1)).toBe(1);
  await b.run(jobs(6), () => {});
  expect(f.log.peak.get(1)).toBe(2);
  await b.close();
});

test("without GPU capacity the batch stops instead of failing its designs", async () => {
  const f = fake(() => ({}), 100);
  await expect(solve(f, jobs(3), { retries: 1 })).rejects.toThrow("no GPU sandbox could be started, 3 designs unsolved: no GPU capacity");
  const once = fake(() => ({}), 1);
  const { b, out } = await solve(once, jobs(3));
  expect(out.size).toBe(3);
  await b.close();
});
