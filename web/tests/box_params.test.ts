import { describe, expect, it } from "vitest";
import { boxGroups, slot0Driver, slotKey, slots } from "../src/box_params";
import { getPath, setField } from "../src/params";

const drv = (sd: number, preset = "Some driver") => ({ preset, re: 6, sd, use_lumped: false });

/** A synced two-slot design as wasm returns it (slot 0 mirrored). */
function twoSlots() {
  return {
    kind: "enclosure",
    driver: drv(130),
    drivers: [
      { driver: drv(130), x: 0, y: 100, polarity: "normal", filter: { kind: "none" }, displacement_l: null },
      { driver: drv(130), x: 0, y: -45, polarity: "normal", filter: { kind: "none" }, displacement_l: null },
    ],
    wiring: "parallel",
    box: { type: "closed" },
    cabinet: { source: "parametric", driver_x: 0, driver_y: 100 },
    sim: { distance: 1 },
  };
}

describe("enclosure driver slots", () => {
  it("reads a design saved before driver slots as one slot", () => {
    const old = { driver: drv(120), cabinet: { driver_x: 5, driver_y: 30 } };
    expect(slots(old)).toEqual([{ driver: old.driver, x: 5, y: 30 }]);
    expect(slot0Driver(old)).toBe(old.driver);
    expect(slotKey(old)).toEqual([[5, 30, 120]]);
  });

  it("keys the radiation on every slot's position and Sd", () => {
    const d = twoSlots();
    const k = JSON.stringify(slotKey(d));
    expect(slotKey(d)).toEqual([[0, 100, 130], [0, -45, 130]]);
    d.drivers[1].y = -60;
    expect(JSON.stringify(slotKey(d))).not.toBe(k);
    d.drivers[1].y = -45;
    d.drivers[1].driver.sd = 200;
    expect(JSON.stringify(slotKey(d))).not.toBe(k);
  });

  it("edits slot 0 from the driver and cabinet panels", () => {
    const groups = boxGroups([{ name: "Other", source: "", sensitivity_db: 88, driver: drv(90, "Other") }], [], () => null, { fb: () => null, lengthFor: () => null });
    const fields = groups.flatMap((g) => g.fields);
    const driverPaths = groups.find((g) => g.id === "driver")!.fields.map((f) => f.path);
    expect(driverPaths.every((p) => p.startsWith("drivers.0.driver."))).toBe(true);
    expect(fields.some((f) => f.path.startsWith("driver.") || f.path.startsWith("cabinet.driver_"))).toBe(false);
    const d = twoSlots();
    expect(getPath(d, "drivers.0.driver.sd")).toBe(130);
    const y = fields.find((f) => f.path === "drivers.0.y")!;
    setField(d, y, 80);
    expect(d.drivers[0].y).toBe(80);
    expect(d.drivers[1].y).toBe(-45);
    // Picking a preset replaces slot 0's driver only.
    const model = fields.find((f) => f.path === "drivers.0.driver.preset")!;
    setField(d, model, "Other");
    expect(d.drivers[0].driver.sd).toBe(90);
    expect(d.drivers[1].driver.sd).toBe(130);
    expect(model.get!(d)).toBe("Other");
  });
});
