# Casting a waveguide in concrete from a printed TPU mould

Silicone mould rubber costs about $250 a gallon. You can skip it by printing the **negative** straight in flexible TPU, bolting it together and pouring concrete into it. TPU is cheap and tough, and it peels off a cast. The mould is ready for the next pour as soon as the cast is out.

In the Studio, pick **TPU mould (concrete)** next to **Export STL**. The mould parts on the flat faceplate front, so it needs **Faceplate → Front** set to *Flat flange*; a rolled lip has no such face, and the export refuses it. The download is a zip with three print-ready STLs and a `README.txt` for that design. The README lists bolts, the concrete weight, vents, holes to drill and the release check. The hosted build makes the mould with `api/_lib/mould.ts`; the local server uses `python/waveopt_studio/mould.py`.

## The parts

A whole horn can't come out of two halves alone. The outer body slides off sideways, but the flare and bore only come out along the axis. So the mould has three parts:

| Part | What it does | Print |
|---|---|---|
| `core` | A base slab under the faceplate front. A plug on it fills the flare and bore, and pins mould the faceplate screw holes. It pulls straight out of the mouth. | Slab on the bed |
| `half-R`, `half-L` | Wrap the outer body. They split on the x = 0 or y = 0 plane, whichever leaves less undercut, and slide off sideways. | Outer face on the bed, parting face up |

Cast **mouth down**. The rear (driver) face is the open top: fill to the brim and screed it flat.

**Clamping:**
- M5 bolts across the seam flanges hold the halves together.
- M5 bolts through a bottom lip hold the halves down on the slab. Concrete under the faceplate pushes them up (`pour.uplift_N`).

**Registration and vents:**
- Bumps on half-R sit in sockets on half-L.
- 3 mm vents run up from the rim of the faceplate back. That flat face is the one big air trap in a mouth-down pour.

**Holes:**
- Holes that open on the faceplate front are cast in.
- Holes in the rear face (driver inserts) are listed with positions for drilling after casting.

## Print

- **Filament:** TPU 95A. 85A comes off the cast more easily but is harder to print.
- **Settings:** 2–3 walls and 10–15% gyroid infill. Concrete is far less demanding than resin.

## Cast

1. Coat every cavity face with release: form oil, vegetable oil or Vaseline.
2. Seal the parting faces with a thin film of Vaseline.
3. Stand the core on a level surface. Close the halves round it, then bolt the seam flanges and the lips.
4. Pour a fine concrete mix at pancake-batter consistency. Tap or vibrate to raise air, and watch for concrete in the vents. Screed the top flat.
5. Cure for 24–48 h, kept damp.
6. Unbolt, slide the halves off and lift the cast off the core. Snap off the vent sprues.

## The release check

The export slides each part 1 mm and 5 mm along its pull direction and measures how much of it runs into the cast:

- `release.<part>.undercut_cm3_per_mm`: how much is in the way per mm of pull.
- `locked`: the part does not slide straight off.

TPU flexes past shallow undercuts, such as the ~0.6 cm³/mm on the halves of some rectangular horns. A few cm³/mm or more will trap the part. A dome tweeter's pocket is wider than the bore, so it traps the core.

## Sources

- [Hackaday: casting concrete with a 3D-printed mould](https://hackaday.com/tag/tpu-mold)
- [3printr: concrete figures from 3D-printed moulds](https://3printr.com/youtuber-shows-how-to-make-your-own-concrete-figures-with-3d-printed-moulds-1472418)
- [Additively manufactured TPU mould for concrete casting (Rapid Prototyping Journal, 2022)](https://www.emerald.com/insight/content/doi/10.1108/RPJ-11-2021-0307/full/html)
- [TPU and hybrid TPU-PLA formwork for precast concrete (Illinois)](https://experts.illinois.edu/en/publications/additive-manufacturing-of-tpu-and-hybrid-tpu-pla-formwork-for-cus/)
- [eSUN on TPU 95A for moulds](https://www.esun3d.com/news/12428/)
