# Natural rock for the handle generator: research and design

The first handle generator made smooth blobs: ellipsoids melted together, with
noise on top. They read as cartoon stones, because real rock gets its shape from
how it breaks and how it wears, and the blobs did neither. This note collects what
shapes rock in nature and in procedural modelling, and how each idea became a
control in `web/src/handles/rock.ts`.

![Contact sheet](images/handles/contact-sheet.jpg)

## 1. What makes a stone look like a stone

Looking at real boulders, climbing holds and cast stone side by side, the cues
that separate "rock" from "blob" are:

1. **Planar facets with crisp but softened edges.** Rock breaks along planes
   (joints, bedding, cleavage), then its edges and corners round off.
2. **A broad, self-similar spectrum of relief.** Rock surfaces look rough at
   every scale, in a statistically predictable way, not as a single
   wavelength of bumps.
3. **Two kinds of surface on one stone:** granular fresh fractures and a
   smoother, worn rind.
4. **Process marks:** pits, cells, grooves, dishes, layers and ripples, each
   oriented by gravity, water or the stress that broke the rock.
5. **Asymmetry.** Stones are rarely symmetric; when they are, it reads as made
   by people (as climbing holds often are).

## 2. Fracture: joints, blocks and flakes

**Rocks break into cube-like pieces on average.** Domokos, Jerolmack, Kun and
Török (PNAS 2020) showed that repeatedly slicing a solid with random planes gives
fragments whose average number of faces, vertices and edges tends to the cube's
(6, 8, 12). They matched this against hundreds of field rocks and found weathered
and blasted fragments alike
([Plato's cube and the natural geometry of fragmentation](https://arxiv.org/pdf/1912.04628)).
Outcrops break along **joint sets**: families of near-parallel fractures, often
two or three near-orthogonal sets, which is what makes blocky boulders.

→ **Joints / Joint sets / Joint depth.** The archetype body is cut by planes
from one to three orientation families (the second family is orthogonal to the
first, the third to both), scattered ±12° within a family. Each family cuts both
sides of the block. Planes always face out of the wall so the back stays whole,
their depth is capped so small holds keep their size, and they keep out of a
ring around every bolt so a joint never breaks the counterbore wall.

**Conchoidal fracture.** Fine-grained or glassy rock (flint, chert, obsidian)
breaks along smooth curved surfaces like the inside of a shell, following the
stress rather than any plane of weakness. The faces carry **Wallner lines**:
concentric ripples spreading from the fracture origin
([Conchoidal fracture](https://en.wikipedia-on-ipfs.org/wiki/Conchoidal_fracture),
[Rock & Gem: Conchoidal fracture](https://www.rockngem.com/conchoidal-fracture-lucky-break/),
[shatter-cone fracture mechanics](https://www.impact-structures.com/impact-rocks-impactites/the-shatter-cone-page/shatter-coning-some-fracture-mechanical-aspects/)).

→ **Conchoidal** turns each joint from a plane into the inside of a large sphere
(a flake scar), so the faces bow into the stone. **Wallner rings** add decaying
concentric ripples, their wavelength widening outward, around a few origins.

**Columnar jointing** (basalt) cracks cooling lava into hexagonal columns.

→ With **Radial order** set, the joints become a ring of near-vertical column
walls around the wall normal plus a ring of spalled bevels (the basalt preset
uses 6).

## 3. Weathering and wear

**Spheroidal weathering.** Water gets into a jointed block along its joints, and
alteration is greatest at the corners, then the edges, then the faces. Blocks
turn into rounded boulders and corestones
([Spheroidal weathering](https://en.wikipedia.org/wiki/Spheroidal_weathering),
[corestones on Arran](https://mountainbeltway.all-geo.org/2017/04/12/weathering-along-perpendicular-joint-sets-arran/)).

→ **Weathering** is the radius of a smooth maximum between the body and each
joint. Corners, where several joints meet, round more than edges, as they do in
the field.

**Abrasion is driven by curvature.** Domokos, Jerolmack, Sipos and Török
modelled river pebbles with a curvature flow (Firey's and Bloore's equations):
high-curvature points erode fast, while flat and concave areas do not erode at
all. Abrasion has two phases: first the edges round without the axes shrinking,
then the whole pebble slowly shrinks while staying convex. A sandstone cube in a
tumbler evolved exactly as predicted
([How river rocks round, PLOS ONE 2014](https://arxiv.org/abs/1311.6574v2)).

→ **Abrasion** scales down the positive (outward) part of all the relief while
leaving hollows untouched: bumps wear, pits stay. The river and gritstone
presets lean on it.

**Fresh breaks and weathered rind.** A stone typically shows granular fresh
fracture faces next to an older, smoother rind. The fracture step records, for
every point, whether it lies on a joint face or on the original surface; the
fractal relief is 1.4× stronger on fresh faces and 0.6× on the rind.

## 4. Fractal roughness

**Fracture surfaces are self-affine.** Profiles across brittle fracture surfaces
scale with a roughness (Hurst) exponent ζ ≈ 0.8 across materials from glass to
metal alloys. This is conjectured to be universal (Bouchaud; Ponson, Bonamy and
Bouchaud report 0.83 ± 0.05 for silica and 0.75 ± 0.03 for an alloy). Sandstone
fractures measure lower, ζ ≈ 0.46
([Bouchaud et al., cond-mat/0608200](https://arxiv.org/pdf/cond-mat/0608200),
[2D scaling of fracture surfaces](https://ar5iv.labs.arxiv.org/html/cond-mat/0601087),
[Fontainebleau sandstone](https://ar5iv.arxiv.org/html/0704.2925)).
Self-affine means amplitude grows as a power of wavelength: A(λ) ∝ λ^H.

→ **Roughness / Largest scale / Hurst H.** Gradient-noise fBm where octave *i*,
at wavelength λᵢ (halving from *Largest scale* down to about two mesh cells),
has amplitude `roughness · (λᵢ / 16 mm)^H`. H = 0.8 is the default for most
rocks; the sandstone preset uses 0.5, which looks grittier because the fine
octaves are relatively stronger. Octaves finer than the mesh can show are
skipped, so the draft preview stays fast.

**Ridged multifractals.** Plain fBm is homogeneous and isotropic, which looks
synthetic. Musgrave's multifractals vary roughness with location. The *ridged*
variant uses `1 − |noise|` to make sharp crests, and weights each octave by the
one before it, so detail piles up on the ridges
([Blender: Musgrave texture](https://docs.blender.org/manual/en/2.80/render/shader_nodes/textures/musgrave.html);
F. K. Musgrave in *Texturing and Modeling: A Procedural Approach*).

→ **Ridged** blends ridged multifractal octaves into the fBm (limestone,
tufa).

**Domain warping.** Feeding warped coordinates into noise (f(p + fbm(p))) gives
the folded, flowing look of sedimentary and flowstone textures
([Inigo Quilez: domain warping](https://iquilezles.org/articles/warp),
[fBm and H](https://iquilezles.org/articles/fbm)).

→ The existing **Warp** controls (tufa uses a strong, short warp), and every
pattern below warps its own coordinates a little so nothing is ruler-straight.

## 5. Erosion marks

**Tafoni and honeycomb weathering.** Cavernous weathering in sandstone and
granite comes mainly from salt crystallising in the pores, together with
wetting and drying. Tafoni are the large cavities; honeycombs are the small,
packed form with thin walls between the cells, often in patches
([Tafoni](https://en.wikipedia.org/wiki/Tafoni),
[Honeycomb weathering](https://en.wikipedia.org/wiki/Honeycomb_weathering)).

→ **Tafoni**: seeded cavities placed on the surface by rejection sampling, half
of them with a smaller cavity nested inside. They are carved as a displacement,
so they cannot leave hidden voids. **Honeycomb**: cellular (Worley) noise with
F2 − F1 walls ([Worley 1996](https://cedric.cnam.fr/~cubaud/PROCEDURAL/worley.pdf)),
masked into patches by low-frequency noise.

**Rillenkarren (solution flutes).** Rain dissolves limestone into small,
straight, closely spaced parallel grooves running down the slope from a crest,
often in a herringbone either side of it. They are a few centimetres wide and
wedge out downslope. Plaster and gypsum experiments under artificial rain
(Glew and Ford, 1980) reproduce them
([hydrodynamic genesis of linear karren](https://arxiv.org/pdf/2011.03821)).

→ **Flutes / Flute spacing**: grooves running down the wall (−y) with rounded
troughs and knife-edge crests. Their depth varies per groove; they are deepest
at the crest of the hold and fade downhill over about six spacings.

**Scallops.** Flowing water etches asymmetric, dish-shaped scallops into soluble
rock. Their length is inversely proportional to flow speed (Curl: a scallop
Reynolds number Re = Uλ/ν ≈ 22 500)
([Scalloping](https://en.wikipedia.org/wiki/Scalloping_(cave_feature)),
[Curl 1974](https://legacy.caves.org/pub/journal/PDF/V36/v36n2-Curl.htm)).

→ **Scallops / Scallop size**: Worley cells stretched along the flow, with
sharp rims (F2 − F1) and the deepest point skewed downstream.

## 6. Layers and waves

**Bedding.** Sedimentary rock is stacked in beds of differing hardness. Weather
picks out the soft beds and leaves the hard ones as ledges.

→ **Bedding / Bed thickness / Dip**: beds along a dipping axis, each with its
own hashed hardness, blended over a fifth of a bed at the boundaries and
warped so the beds undulate.

**Ripple marks.** Wave-formed ripples preserved in sandstone bedding have sharp
crests and broad troughs.

→ **Ripple marks / pitch / angle**: a cusped profile `1 − 2|t|^0.75`, warped.

## 7. Symmetry

Natural stone is asymmetric, but people read symmetry as design, and climbing
holds are often designed that way. Symmetry is a separate control, not a
preset.

→ **Mirror**: blends every relief and erosion field with its mirror image in x
(at 1 the detail is exactly symmetric). Above 0.5 the joints come in mirrored
pairs too. **Radial order**: an n-fold kaleidoscope fold of the detail about the
wall normal. With joints it makes columnar faces.

## 8. Lithology presets

Each rock type sets the controls above the way that rock behaves outdoors. Every
slider stays editable; touching one switches the label to *custom mix*.

| Rock | Joints | Weathering / abrasion | Relief | Marks |
|------|--------|-----------------------|--------|-------|
| Granite | 9, three sets | 0.3 / 0.2 | H 0.8, slightly ridged | a few pits, coarse crystal grain |
| Sandstone | 6, two sets | 0.5 / 0.4 | H 0.5 | bedding, honeycomb, tafoni, faint ripples |
| Limestone | 8, two sets, crisp | 0.15 / 0.1 | H 0.75, ridged | solution pockets, flutes, scallops |
| Gritstone | 5 | 0.75 / 0.6 | H 0.6 | faint bedding, coarse grit |
| Basalt | columnar (6-fold) | 0.1 | H 0.85 | small vesicles |
| Flint | 10, conchoidal | 0.05 | smooth | Wallner rings |
| Tufa | none | 0.5 | H 0.55, strongly ridged, warped | pores, drip flutes |
| River cobble | 5 | 1.0 / 0.9 | faint | none |

## 9. Keeping the field well behaved

Every detail is a displacement of the signed distance field, kept below a slope
of about 1. Along the surface normal the field then stays monotonic, so detail
cannot open hidden voids inside the part (which a printer or a caster would not
forgive). The mesher needs bounds on how fast the field can change, to skip
empty space safely. Each feature is counted either as **slope** (gentle,
bounded per mm) or as **slack** (small but steep, bounded additively),
whichever gives the tighter test at mesh scale. Mesh bounds come from a cheap
lower bound of the field: the base shape minus the most stone the detail can
*add*. Pits, cells, flutes and scallops only carve, so they do not widen the
bounds.

## 10. Concrete

The holds are meant to be cast, so they are rendered in concrete
(`concrete/*` finishes in gooey-audio/speakers' `framework/materials.json`, path
traced by `tools/render`). Formed concrete shows:

- **Bugholes.** Entrapped air at the formwork leaves small surface voids,
  usually no more than 15 mm across. ACI 347.3R grades formed surfaces partly
  by their void ratio
  ([ACI 347.3R-13](https://www.concrete.org/publications/internationalconcreteabstractsportal/m/details/id/51686650),
  [Giatec: bugholes](https://giatecscientific.com/education/bugholes-in-concrete)).
  The texture draws them sparse, with power-law sizes (mostly pinholes, a few
  big voids) and irregular outlines, dark and rough inside, with bowl-shaped
  bump.
- **Cement paste mottling.** Cloudy variation from pour to pour and from
  hydration, plus a slow warm/cool colour drift.
- **Sand.** Single light (quartz) and dark (lithic) grains, and a micro-bump.
- **Aggregate.** Crushed stone, so the sections are angular: Voronoi cells
  shrunk by a paste gap, with warped outlines, in two sizes and four hues. On a
  cast face they ghost faintly through the paste; sandblasting or grinding
  exposes them (`aggregate` 0..1).

![Concrete finishes](images/handles/concrete-finishes.jpg)

## Sources

- Domokos, Jerolmack, Kun, Török, *Plato's cube and the natural geometry of fragmentation*, PNAS 2020 — [arXiv:1912.04628](https://arxiv.org/pdf/1912.04628)
- Domokos, Jerolmack, Sipos, Török, *How river rocks round*, PLOS ONE 2014 — [arXiv:1311.6574](https://arxiv.org/abs/1311.6574v2)
- Bouchaud et al. on fracture-surface roughness — [cond-mat/0608200](https://arxiv.org/pdf/cond-mat/0608200), [cond-mat/0601087](https://ar5iv.labs.arxiv.org/html/cond-mat/0601087); sandstone: [0704.2925](https://ar5iv.arxiv.org/html/0704.2925)
- [Spheroidal weathering](https://en.wikipedia.org/wiki/Spheroidal_weathering) · [Tafoni](https://en.wikipedia.org/wiki/Tafoni) · [Honeycomb weathering](https://en.wikipedia.org/wiki/Honeycomb_weathering) · [Cave scalloping](https://en.wikipedia.org/wiki/Scalloping_(cave_feature)) · [Curl 1974](https://legacy.caves.org/pub/journal/PDF/V36/v36n2-Curl.htm)
- Linear karren hydrodynamics — [arXiv:2011.03821](https://arxiv.org/pdf/2011.03821)
- Conchoidal fracture — [Wikipedia](https://en.wikipedia-on-ipfs.org/wiki/Conchoidal_fracture), [Rock & Gem](https://www.rockngem.com/conchoidal-fracture-lucky-break/), [impact-structures.com](https://www.impact-structures.com/impact-rocks-impactites/the-shatter-cone-page/shatter-coning-some-fracture-mechanical-aspects/)
- Worley, *A cellular texture basis function*, SIGGRAPH 1996 — [PDF](https://cedric.cnam.fr/~cubaud/PROCEDURAL/worley.pdf)
- Musgrave multifractals — [Blender manual](https://docs.blender.org/manual/en/2.80/render/shader_nodes/textures/musgrave.html); Quilez, [domain warping](https://iquilezles.org/articles/warp), [fBm](https://iquilezles.org/articles/fbm)
- ACI 347.3R-13 *Guide to Formed Concrete Surfaces* — [ACI](https://www.concrete.org/publications/internationalconcreteabstractsportal/m/details/id/51686650); [Giatec on bugholes](https://giatecscientific.com/education/bugholes-in-concrete)
