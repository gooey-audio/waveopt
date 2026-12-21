"""Reproduce the framed smoke screen and two local mesh refinements."""

import csv
import json
from pathlib import Path

import numpy as np

from waveopt_studio.config import RUNS_DIR
from waveopt_studio.exterior import GRID, basis, decode, exterior
from waveopt_studio.exterior_api import example

HERE = Path(__file__).parent / "smoke"
SCREEN = sorted(
    {
        43,
        100,
        200,
        300,
        500,
        800,
        1000,
        1500,
        2000,
        2500,
        2600,
        3000,
        3500,
        3750,
        5750,
        6000,
        *range(4000, 5501, 25),
    }
)
CHECK = [500, 2600, *range(4600, 4701, 25)]


def level(p):
    return 20 * np.log10(np.maximum(abs(p), 1e-12))


def screen():
    output = RUNS_DIR / "framed"
    output.mkdir(parents=True, exist_ok=True)
    case = example("smoke")
    drives = {
        g["id"]: dict(input=[int(g["id"].startswith("hf_")), 0], gain=0, delayMs=0, inverted=False)
        for g in case.map["groups"]
        if "normal" in g
    }
    (output / "sum.case.json").write_text(
        json.dumps(dict(geometry=case.model_dump(), frequencies=SCREEN, drives=drives))
    )
    previous = {}
    rows = []
    for edge in (0, 68, 55):
        body = exterior((HERE / "015cd-framed.stl").read_bytes(), case.map, edge)
        result = basis(body, SCREEN if not edge else CHECK)
        print(body["unknowns"], "unknowns,", body["max_edges_mm"])
        for row in result["rows"]:
            f = row["hz"]
            woofer, pl, pr, left, right = decode(row["pressure_pa_per_m_s"])
            for i, r in enumerate(GRID):
                for j, angle in enumerate([45, 30]):
                    window = slice(180 - angle, 181 + angle)
                    s = level(left[i, j] + right[i, j])[window]
                    contrast = (level(left[i, j]) - level(right[i, j]))[window]
                    k = (f, r, j)
                    change = float(np.max(abs(s - previous[k]))) if k in previous else None
                    previous[k] = s
                    rows.append(
                        dict(
                            unknowns=body["unknowns"],
                            hz=f,
                            r_m=r,
                            plane=["XZ", "YZ"][j],
                            elements_per_wavelength=row["elements_per_wavelength"],
                            worst_reciprocity_relative=np.max(row["reciprocity_relative"]),
                            sum_axis_db_pa=s[angle],
                            sum_edge_minus_axis_db=s[-1] - s[angle],
                            sum_peak_minus_axis_db=s.max() - s[angle],
                            sum_dip_minus_axis_db=s.min() - s[angle],
                            dip_deg=int(np.argmin(s)) - angle,
                            span_db=np.ptp(s),
                            difference_minus_sum_axis_db=level(left[i, j, 180] - right[i, j, 180]) - s[angle],
                            edge_left_over_right_db=contrast[-1],
                            max_abs_contrast_db=np.max(abs(contrast)),
                            left_axis_db_pa=level(left[i, j, 180]),
                            right_axis_db_pa=level(right[i, j, 180]),
                            woofer_axis_db_pa=level(woofer[i, j, 180]),
                            port_left_axis_db_pa=level(pl[i, j, 180]),
                            port_right_axis_db_pa=level(pr[i, j, 180]),
                            max_change_db=change,
                        )
                    )
    with (output / "screen.csv").open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    screen()
