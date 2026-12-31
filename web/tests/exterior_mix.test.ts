import { expect, it } from "vitest";
import { mix, stereoPower, velocity, windowStats, type Complex } from "../src/exterior_mix";

it("applies complex transfer, gain, negative phase delay and polarity", () => {
  const d = { input: [1, 0] as Complex, gain: 20, inverted: false, delayMs: 0.25 };
  expect(velocity(d, 1000)[1]).toBeCloseTo(-10);
  expect(velocity({ ...d, phaseDeg: 90 }, 1000)[0]).toBeCloseTo(10);
  expect(velocity({ ...d, muted: true }, 1000)).toEqual([0, 0]);
  expect(velocity({ ...d, inverted: true }, 1000)[1]).toBeCloseTo(10);
  expect(velocity({ ...d, filter: { 1000: [0, 1] } }, 1000)[0]).toBeCloseTo(10);
});
it("keeps physical left and right fixed when swapping program channels", () => {
  const cols: Complex[][] = [
    [
      [1, 0],
      [2, 1],
      [3, 0],
    ],
    [
      [3, 0],
      [2, 1],
      [1, 0],
    ],
  ];
  expect(
    mix(cols, [
      [1, 0],
      [1, 0],
    ]),
  ).toEqual([
    [4, 0],
    [4, 2],
    [4, 0],
  ]);
  expect(
    mix(cols, [
      [1, 0],
      [-1, 0],
    ]),
  ).toEqual([
    [-2, 0],
    [0, 0],
    [2, 0],
  ]);
  expect(
    mix(cols, [
      [0, 0],
      [1, 0],
    ]),
  ).toEqual(cols[1]);
  expect(mix([cols[0]], [[1, 0]])).toEqual(cols[0]);
  expect(stereoPower([1, 0], [-1, 0], [0, 0])).toBe(2);
  expect(stereoPower([1, 0], [-1, 0], [1, 0])).toBe(0);
  expect(windowStats([2, -3, 4], 1)).toMatchObject({ centre: -3, peak: 7, span: 7 });
});
