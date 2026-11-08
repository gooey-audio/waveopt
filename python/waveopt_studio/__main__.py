"""Command line: `python -m waveopt_studio serve|solve|box-solve|export|matrix|cloud ...`."""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path


def _load_design(arg: str) -> dict:
    from . import geometry

    if arg.startswith("preset:"):
        name = arg[len("preset:") :]
        everything = geometry.presets() + geometry.enclosure_presets()
        for p in everything:
            if p["name"] == name:
                return p
        for p in everything:
            if p["name"].startswith(name):
                return p
        raise SystemExit(f"unknown preset {name}")
    return json.loads(Path(arg).read_text())


def _load_target(arg: str | None) -> dict | None:
    """`--target`: inline JSON or a JSON file path."""
    if not arg:
        return None
    text = arg if arg.lstrip().startswith("{") else Path(arg).read_text()
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"--target is not valid JSON: {exc}")


def _fmt_score(s: dict | None) -> str:
    if not s or s.get("score") is None:
        return "-"
    return f"{s['score']:.1f} ({s['verdict']})"


def _print_scores(a: dict) -> None:
    """Headline score, then both scorers when the result has them."""
    print(f"score {_fmt_score(a)}" + (f" [{a['scorer']}]" if a.get("scorer") else ""))
    for name, s in (a.get("scores") or {}).items():
        print(f"  {name:<10} {_fmt_score(s)}" + (f"  {s['label']}" if s.get("label") else ""))


def cmd_serve(args) -> None:
    import uvicorn

    from .server import create_app

    app = create_app(start_solver=not args.no_solver)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


def cmd_solve(args) -> None:
    from .jobs import JobManager
    from .solvers import LocalBeat

    if args.backend == "rust":
        from .rust_bem import RustBem

        backends = {"rust": RustBem()}
    elif args.backend == "beat-cloud":
        from .runpod.session import CloudBackend

        backends = {"beat-cloud": CloudBackend.from_env()}
    else:
        backends = {"beat-cpu": LocalBeat()}
    mgr = JobManager(backends)
    design = _load_design(args.design)
    try:
        job = mgr.submit(design, args.tier, args.backend, scorer=args.scorer, target=_load_target(args.target))
    except ValueError as exc:
        raise SystemExit(str(exc))
    seen = 0
    while job.state not in ("done", "error", "cancelled"):
        time.sleep(0.2)
        for ev in job.events[seen:]:
            seen += 1
            if ev["type"] == "freq":
                print(f"  {ev['freq']:8.0f} Hz  ({ev['done']}/{ev['total']}, {ev['elapsed_s']:.1f} s)", flush=True)
            elif ev["type"] == "status":
                print(ev["message"], flush=True)
    if job.state != "done":
        raise SystemExit(f"job {job.state}: {job.error}")
    a = job.analysis
    _print_scores(a)
    for n in a["notes_good"]:
        print("  +", n)
    for n in a["notes_bad"]:
        print("  -", n)
    if args.output:
        Path(args.output).write_text(json.dumps(a))
        print("wrote", args.output)
    for b in backends.values():
        getattr(b, "terminate", lambda: None)()


def cmd_box_solve(args) -> None:
    from . import geometry

    arg = args.design
    design = None
    if arg.startswith("preset:"):
        name = arg[len("preset:") :]
        design = next((p for p in geometry.enclosure_presets() if p["name"] == name or p["name"].startswith(name)), None)
        if design is None:
            raise SystemExit(f"unknown enclosure preset {name}")
    else:
        design = json.loads(Path(arg).read_text())
    from . import enclosure_score

    nonlinear = None
    if args.nonlinear or args.drive is not None:
        nonlinear = {"drive_v": args.drive} if args.drive is not None else True
    try:
        r = geometry.lem_solve(design, nonlinear=nonlinear)
    except (geometry.GeometryError, ValueError) as exc:
        raise SystemExit(str(exc))
    try:
        r["scoring"] = enclosure_score.score_lem(r, design=design, scorer=args.scorer, target=_load_target(args.target))
    except ValueError as exc:
        raise SystemExit(str(exc))
    d = r["derived"]

    def fmt(v, unit="", digits=1):
        return "-" if v is None else f"{v:.{digits}f}{unit}"

    print(f"{design.get('name', 'enclosure')}: {design['box']['type']}, Vb {design['box'].get('vb', 0):g} L")
    print(f"  Fs {fmt(d['fs'], ' Hz')}  Qts {fmt(d['qts'], '', 3)}  Vas {fmt(d['vas'], ' L')}  Bl {fmt(d['bl'], ' Tm', 2)}  Mms {fmt(d['mms'], ' g')}")
    print(f"  Fc {fmt(d.get('fc'), ' Hz')}  Qtc {fmt(d.get('qtc'), '', 3)}  Fb {fmt(d.get('fb'), ' Hz')}  port {fmt(d.get('port_length'), ' mm', 0)}")
    print(f"  F3 {fmt(d.get('f3'), ' Hz')}  F10 {fmt(d.get('f10'), ' Hz')}  sensitivity {fmt(d['sensitivity_2v83_db'], ' dB/2.83V')}  max SPL {fmt(d['max_spl_passband_db'], ' dB')}")
    print("  " + d["alignment_hint"])
    for w in r["warnings"] + r["notes"]:
        print("  -", w)
    nl = r.get("nonlinear")
    if nl:
        print(f"  {nl['label']} at {nl['drive_v']:g} V:")
        for i, f in enumerate(nl["freqs"]):
            row = f"    {f:6.1f} Hz  THD {fmt(nl['thd_pct'][i], ' %', 2)}  H2 {fmt(nl['h2_pct'][i], ' %', 2)}  H3 {fmt(nl['h3_pct'][i], ' %', 2)}  compression {fmt(nl['compression_db'][i], ' dB', 2)}"
            if nl.get("strouhal") is not None:
                row += f"  port {fmt(nl['port_velocity_ms'][i], ' m/s')} St {fmt(nl['strouhal'][i], '', 2)}{' chuffing risk' if nl['chuffing_risk'][i] else ''}"
            print(row)
        for n in nl["notes"]:
            print("    -", n)
    print("  lumped " + " · ".join(f"{k} {_fmt_score(v)}" for k, v in r["scoring"]["scores"].items()) + f"  (headline: {args.scorer})")
    if r["scoring"]["score"] is None:
        for n in r["scoring"]["notes_bad"]:
            print("  -", n)
    if args.output:
        Path(args.output).write_text(json.dumps(r))
        print("wrote", args.output)


def cmd_export(args) -> None:
    from . import export

    if args.split == "1":
        out = Path(args.output)
        data, report = export.export_stl(_load_design(args.design), args.tier, stem=out.stem)
        if "extras" in report:
            # A stand or brackets come as a kit: the body STL plus the extras, zipped.
            out = out.with_suffix(".zip")
            print("wrote kit", out)
        out.write_bytes(data)
        print(json.dumps(report, indent=2))
        return
    if args.split in ("mould", "mould4"):
        from . import mould

        out = Path(args.output).with_suffix(".zip")
        data, report = mould.export_mould(_load_design(args.design), args.tier, stem=out.stem, split=4 if args.split == "mould4" else 2)
        out.write_bytes(data)
        print("wrote", out)
        print(json.dumps(report, indent=2, default=float))
        return
    from . import split

    parts, report = split.print_kit(_load_design(args.design), args.tier, c4=args.c4)
    keep = {"2": ("half",), "4": ("quarter",), "kit": ("full", "half", "quarter")}[args.split]
    out = Path(args.output)
    stem = out.with_suffix("") if out.suffix.lower() == ".stl" else out
    for name, solid in parts.items():
        if name.startswith(keep):
            path = stem.parent / f"{stem.name}-{name}.stl"
            path.write_bytes(export.stl_bytes(solid))
            print("wrote", path)
    print(json.dumps({k: report[k] for k in ("pins", "parts", "quadrant_mismatch", "seam_mismatch") if k in report}, indent=2, default=float))


def cmd_compare(args) -> None:
    from . import measured

    out = Path(args.output)
    s = measured.run(Path(args.sim), Path(args.meas), out, smooth=args.smooth, band=(args.f_lo, args.f_hi))
    for plane, r in s["planes"].items():
        lo, hi = r["band_hz"]
        rms = "  ".join(f"{a}° {v:.1f}" for a, v in r["rms_db"].items())
        pc = r["pattern_control_hz"]
        print(f"{plane.upper()} {lo:.0f}–{hi:.0f} Hz  RMS dB: {rms}")
        print(f"   beamwidth error {r['beamwidth_error_pct_rms']:.0f}% RMS, pattern control from {pc['measured']:.0f} Hz measured / {pc['sim']:.0f} Hz BEM")
    print("wrote", out, "and", out.with_suffix(".json"))


def cmd_cloud(args) -> None:
    from .runpod import cli as cloud_cli

    cloud_cli.main(args.cloud_args)


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    ap = argparse.ArgumentParser(prog="waveopt-studio")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="run the studio web server")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--no-solver", action="store_true", help="do not start the BEAT worker")
    s.set_defaults(fn=cmd_serve)
    s = sub.add_parser("solve", help="simulate a design and print the score")
    s.add_argument("design", help="design JSON path or preset:<name>")
    s.add_argument("--tier", default="quick")
    s.add_argument("--backend", default="rust", choices=["rust", "beat-cpu", "beat-cloud"])
    s.add_argument("-o", "--output")
    s.add_argument("--scorer", default="flat", choices=["flat", "preference"], help="enclosures: the headline score (both are computed)")
    s.add_argument("--target", help="enclosures: target JSON (inline or a file path), see docs/enclosure.md")
    s.set_defaults(fn=cmd_solve)
    s = sub.add_parser("box-solve", help="lumped-element enclosure solve (driver + box)")
    s.add_argument("design", help="enclosure JSON path or preset:<name>")
    s.add_argument("-o", "--output", help="write the full response JSON")
    s.add_argument("--scorer", default="flat", choices=["flat", "preference"], help="the headline lumped score (both are computed)")
    s.add_argument("--target", help="target JSON (inline or a file path), see docs/enclosure.md")
    s.add_argument("--nonlinear", action="store_true", help="add the nonlinearity proxy (THD, compression, port Strouhal); the distortion term is then scored")
    s.add_argument("--drive", type=float, help="source voltage of the nonlinear analysis (V rms; implies --nonlinear)")
    s.set_defaults(fn=cmd_box_solve)
    s = sub.add_parser("export", help="export a printable STL with holes")
    s.add_argument("design")
    s.add_argument("-o", "--output", default="waveguide.stl", help="STL path, or file prefix with --split")
    s.add_argument(
        "--split",
        default="1",
        choices=["1", "2", "4", "kit", "mould", "mould4"],
        help="cut into halves/quarters with dowel holes for small beds; kit writes full, halves and quarters; "
        "mould/mould4 write the TPU casting mould in halves/quadrants as a zip",
    )
    s.add_argument("--c4", action="store_true", help="rotationally symmetric design: dowels by quarter turns, identical quarters")
    s.add_argument(
        "--tier",
        default="print",
        choices=["preview", "print"],
        help="surface mesh: print = fine facets (~0.01 mm off the true surface, larger files); preview = the 3D-view mesh",
    )
    s.set_defaults(fn=cmd_export)
    from .matrix import add_parser as add_matrix
    from .report import cli_add as add_report

    add_matrix(sub)
    add_report(sub)
    s = sub.add_parser("compare", help="overlay measured polars (REW text exports) on a solve -o run")
    s.add_argument("--sim", required=True, help="analysis JSON from `solve -o`")
    s.add_argument("--meas", required=True, help="directory of REW exports named h_+30.txt, v_-20.txt, ...")
    s.add_argument("-o", "--output", default="compare.png", help="plot (PNG); the summary goes next to it as .json")
    s.add_argument("--smooth", type=float, default=6.0, help="1/N octave smoothing of the measurement (0 = none)")
    s.add_argument("--f-lo", type=float, default=1500.0)
    s.add_argument("--f-hi", type=float, default=16000.0)
    s.set_defaults(fn=cmd_compare)

    s = sub.add_parser("cloud", help="RunPod GPU solver (setup/start/stop/status/teardown)")
    s.add_argument("cloud_args", nargs=argparse.REMAINDER)
    s.set_defaults(fn=cmd_cloud)
    args = ap.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main(sys.argv[1:])
