import { describe, expect, it } from "vitest";
import { Field, decodeU16 } from "../src/fem/field";
import { BANDS, colorAt, dbWindow } from "../src/colormap";

describe("vibration field", () => {
  it("decodes little-endian u16 base64", () => {
    // [1, 256, 600] → 01 00 00 01 58 02
    expect(Array.from(decodeU16(btoa(String.fromCharCode(1, 0, 0, 1, 0x58, 2))))).toEqual([1, 256, 600]);
  });

  it("maps frames to dB and finds the peak above the floor", () => {
    const enc = (v: number[]) => btoa(String.fromCharCode(...v.flatMap((x) => [x & 255, x >> 8])));
    const f = new Field({
      encoding: "u16le", scale_db: 0.1, offset_db: -60, nodes: 3, n_freqs: 2,
      v_db: enc([0, 600, 700, 0, 1000, 650]), min_db: 0, max_db: 40,
      bands: { centres_hz: [100], edges_hz: [[89, 112]], v_db: enc([0, 800, 800]) },
    });
    expect(f.nFreqs).toBe(2);
    expect(f.nBands).toBe(1);
    expect(Array.from(f.frame(1))).toEqual([-60, 40, 5]);
    expect(Field.peak(f.frame(0), -60)).toEqual({ db: 10, node: 2 });
    expect(f.frame(0, true)[1]).toBeCloseTo(20);
  });

  it("colour ramp runs blue to red, clamped, with discrete bands", () => {
    expect(colorAt(-1)).toEqual([0, 0, 1]);
    expect(colorAt(2)).toEqual([1, 0, 0]);
    expect(colorAt(0.5)).toEqual([0, 1, 0]);
    expect(colorAt(0.5, true)).toEqual([0, 1, 0]);
    // Banded: every value inside a band gets the band's colour.
    expect(colorAt(0.01, true)).toEqual(colorAt(0.1, true));
    expect(colorAt(1, true)).toEqual([1, 0, 0]);
    expect(new Set([...Array(90)].map((_, i) => colorAt(i / 89, true).join())).size).toBe(BANDS);
    expect(dbWindow(30, 40, 40)).toBeCloseTo(0.75);
  });
});
