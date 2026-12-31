// Build (or reuse) the Modal worker image for HEAD and print what a worker sandbox sees.
//   bun src/modal-probe.ts [--variant generic|v3] [--cpu 4]
import { parseArgs } from "node:util";
import { ModalBackend, type CpuVariant } from "./modal.ts";
import { sourceInfo } from "./source.ts";

const { values } = parseArgs({ options: { variant: { type: "string", default: "generic" }, cpu: { type: "string", default: "4" } } });
const b = await ModalBackend.create({ source: sourceInfo(), variant: values.variant as CpuVariant, cpu: Number(values.cpu) });
console.log(await b.probe("nproc; grep -c ^processor /proc/cpuinfo; grep -m1 'model name' /proc/cpuinfo; grep -o -m1 -w avx2 /proc/cpuinfo; grep -o -m1 -w avx512f /proc/cpuinfo; cat /sys/fs/cgroup/cpu.max 2>/dev/null; free -m | head -2; cat /opt/wgsearch/source.json; horn-cli wg evaluate preset:'Round OS' --tier quick | head -c 300"));
console.log(JSON.stringify(b.report()));
await b.close();
