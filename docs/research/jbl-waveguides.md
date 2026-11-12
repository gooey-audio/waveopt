# JBL horns and waveguides: a catalog for modelling

This is a survey of JBL's horn and waveguide designs from 1946 to 2025. It is grouped into twelve families by wall geometry, so we can pick which families WaveOpt Studio should model next. Each entry gives the model numbers, what used them, a short geometric description and links.

**On sources.** lansingheritage.org and audioheritage.org block automated fetches, so most links go to:
- jblpro.com scans of the original spec sheets;
- audio-database.com (one page per model);
- spec-sheet PDFs on fullcompass.com and goknight.com;
- Google Patents.

The audioheritage.org links that do appear were found through search; nobody checked them by fetching.

**Two gotchas:**
- JBL reused part numbers. "2392" is both a 1970s lens assembly (2311 horn + 2308 lens) and a 1990s large-format Bi-Radial horn.
- Patents are tied to products only where this doc says so. Where the link is inferred rather than stated by JBL, the entry says "inferred".

## Where each family stands

| # | Family | Status in WaveOpt |
|---|---|---|
| 1 | Acoustic lenses | **Done.** Slant-plate and serpentine lenses, with HL91-style and HL89-style presets (see [studio.md § Acoustic lens](../studio.md#acoustic-lens)). Perforated-plate lenses are not modelled. |
| 2 | Radial / sectoral | Chosen. New wall law: conical H walls, exponential V flare. |
| 3 | Vaned / multicell | Not planned. Needs thin internal vanes in the BEM. |
| 4 | Tweeter slot and ring horns | Not planned. |
| 5 | Bi-Radial / Optimized Aperture | Chosen. Power-series walls set separately per plane, with an optional diffraction slot. |
| 6 | Asymmetric / defined coverage | Not planned. Needs mouths that are not centred on the throat axis. |
| 7 | Progressive Transition | Chosen. A least-energy surface between control curves. |
| 8 | Image Control Waveguide | Chosen. Coverage set in an oblique plane, plus dimples and knuckles on the current OS-SE wall. |
| 9 | High-Definition Imaging | Chosen. X creases already exist as "+ Diagonal creases" and the `crease_rect` preset, so this needs only a preset. |
| 10 | Elliptical Oblate Spheroidal | Largely covered by OS-SE with an oval rim. |
| 11 | Multi-source integrated waveguides | Out of scope: several sources and porous walls. |
| 12 | Cabinet-formed horns, reflectors, bass horns | Out of scope. |

All four chosen families can be written as the current `r(z, θ)` surface: a round throat, star-shaped sections and rings at constant z. The loft and the BEM mesher therefore stay as they are. The one change needed first is a 3D offset for the printed outer shell. Today the shell is offset only along each meridian, and a long, narrow diffraction slot would print with thin walls.

---

## 1. Acoustic lenses (1950s–80s)

A lens is a stack of plates in front of the horn mouth. JBL's own description of the two kinds:
- **Perforated plates:** ring-shaped screens whose stacked inner openings trace a hyperbola in every plane. They give a conical pattern.
- **Slant plates:** parallel plates whose front edges follow a calculated hyperbola. The plates set the horizontal pattern; the horn behind sets the vertical pattern.

Short names for links:
- **AD** = `https://audio-database.com/JBL/unit/<model>.html`
- **JBL-lens** = https://jblpro.com/en-US/site_elements/2301-2390-2391-2392-2395-information (Acoustic Lens Family brochure, 1982)

**Perforated-plate lenses**

| Model | Used with / in | Geometry | Coverage | Links |
|---|---|---|---|---|
| 1217-1290 / HL87, the "potato masher" | 175 and LE175 drivers (175DLH); C34, C40 Harkness, L101 Lancer | Short die-cast exponential horn, 1" throat, with 5 perforated rings. Lens 133 mm across. | 60° cone above 1.2 kHz | [AD hl87](https://audio-database.com/JBL/unit/hl87.html), [radiomuseum](https://www.radiomuseum.org/r/altec_lans_jbl_175dlh.html) |
| 537-500 / HL88, the "beehive" | 375 driver, crossover 500 Hz | Round cast exponential horn, 2" throat, with 14 perforated rings. Lens 343 mm across. | 70° cone | [AD hl88](https://audio-database.com/JBL/unit/hl88.html), [radiomuseum](https://www.radiomuseum.org/r/altec_lans_jbl_537_500.html) |
| 2305 (1971) | Pro | Pro version of the HL87 type, 133 mm across. | 90° cone | [AD 2305](https://audio-database.com/JBL/unit/2305.html) |
| 2301 (1976) | Pro | Perforated ring stack on a 1" horn with a front flange, 146 mm across. | 90° cone, Q = 4 | [JBL-lens](https://jblpro.com/en-US/site_elements/2301-2390-2391-2392-2395-information) |

**Slant-plate and folded-plate lenses**

| Model | Used with / in | Geometry | Coverage | Links |
|---|---|---|---|---|
| 537-509 / HL89 "Gold Wing" (H5039 horn + L5090 lens); pro 2390 (2309 + 2310) | Hartsfield (from 1954) | Rectangular cast exponential horn, 2" throat. The plates are bent into a 45° wave to keep the lens shallow; lens 505 × 178 × 118 mm. | 100° × 45° | [AD hl89](https://audio-database.com/JBL/unit/hl89.html), [radiomuseum](https://www.radiomuseum.org/r/altec_lans_jbl_537_509.html) |
| HL90; pro 2395 | 1971 onward | Elliptical-mouth exponential horn feeding a 914 mm-wide slant-plate lens. | 140° × 45°, Q = 3.6 | [AD hl90](https://audio-database.com/JBL/unit/hl90.html) |
| HL91 (H91 horn + L91 lens) | L200, Olympus S7, C50SM | Lens 250 × 150 × 60 mm on a die-cast exponential horn, 1" throat. | 90° × 45° | [AD hl91](https://audio-database.com/JBL/unit/hl91.html) |
| HL92 (H92 horn + L91 lens) | L300 | Same lens on a longer horn, so it can cross over at 800 Hz. | 90° × 45° | [AD hl92](https://audio-database.com/JBL/unit/hl92.html) |
| HL93 | 375 driver in the Olympus S8 | Same lens on a very short horn, 2" throat. | 90° × 45° | [AD hl93](https://audio-database.com/JBL/unit/hl93.html) |
| 2391 | 4320 | 11 plates tilted 38° with a hyperbolic front face. | 80° × 45° | [AD 4320](https://audio-database.com/JBL/speaker/4320.html) |
| 2307 / 2311 / 2312 horns + 2308 lens | 4341/4343/4345, 4350, 4333 | 1" exponential horns of three lengths with a shared 254 mm lens. | 80° × 45° | [AD 2307](https://audio-database.com/JBL/unit/2307.html), [AD 2308](https://audio-database.com/JBL/unit/2308.html) |
| L100 Classic / L82 (2018 onward) | Consumer | Shallow waveguide with a perforated lens over a 1" titanium dome. | n/a | [announcement](https://hometechnologyreview.com/jbl-announces-the-l100-classic-loudspeaker/) |

**Origin:** Kock (Bell Labs), US2684724A "Sound wave refractor": [patent](https://patents.google.com/patent/US2684724A/en).

## 2. Radial / sectoral horns (1971)

Straight side walls give a sharp-edged horizontal pattern; the vertical flare is exponential and "softer". There are no internal dividers.

| Model | Geometry | Coverage |
|---|---|---|
| 2340 | Bent 90° at the throat for shallow spaces, 1" throat | 60° × 80° |
| 2345 | Compact, 568 mm wide | 90° × 40° |
| 2350 | Large, 803 mm wide, needs the 2328 adaptor | 90° × 40° |
| 2355 | Narrow version of the 2350 | 60° × 40° |
| 2356 | Long-throw composite horn, 838 × 419 × 1238 mm | 40° × 20° |

Links: [2340–2355 brochure](https://jblpro.com/en-US/site_elements/2340-2345-2350-2355-information), [AD 2350](https://audio-database.com/JBL/unit/2350.html), [AD 2356](https://audio-database.com/JBL/unit/2356.html).

The throat adaptors are listed in the [adaptor sheet](https://jblpro.com/en-US/site_elements/2327-2328-2329-2330-information):

| Adaptor | Purpose |
|---|---|
| 2327 | 2" horn to a 1" driver |
| 2328 | 2" driver to a rectangular horn entry |
| 2329 | Y-shaped, two drivers into one horn |
| 2330 | 2" driver to a 1.4" horn entry |

## 3. Vaned, multicell and distributed-source horns

- **2397 "Smith horn"** (about 1971 into the 1980s)
  - Geometry: five radial vanes split a narrow throat into six exponential paths. The paths end in a near-semicircular slit mouth, 95 × 660 mm.
  - Coverage: 140° × 60°.
  - Links: [JBL sheet](https://jblpro.com/en-US/site_elements/2397-information), [AD 2397](https://audio-database.com/JBL/unit/2397.html).
  - Background: B. H. Smith, "A Distributed Source Horn", Audio Engineering, January 1951 ([issue](https://www.worldradiohistory.com/Archive-All-Audio/Archive-Audio/50s/Audio-1951-Jan.pdf)).
- **H1000 multicell** (1947 to about 1952): sold only as a package with the D175 driver. There is little published data.
- **VTX V20 / V25-II multipath HF waveguide** (2015–16)
  - Geometry: a path is split by vanes whenever it gets wider than half a wavelength; all paths are the same length.
  - Likely patent (inferred): [US9571923B2](https://patents.google.com/patent/US9571923B2/en).

## 4. Tweeter slot and ring horns

| Model | Geometry | Coverage |
|---|---|---|
| 075 / 2402 | Ring-radiator ("bullet") tweeter: round exponential horn with a bullet-shaped phase plug | 40° cone at 10 kHz (2402) |
| 077 / 2405 | Diffraction slot, 79 × 18 mm | 140° × 40° at 10 kHz |
| 2403 | Small elliptical mouth, 64 × 32 mm | n/a |

Links: [2402H](https://jblpro.com/en-US/site_elements/2402h-information), [2405H](https://jblpro.com/en-US/site_elements/2405h-information), [AD 075](https://audio-database.com/JBL/unit/075.html), [AD 077](https://audio-database.com/JBL/unit/077.html), [AD 2403](https://audio-database.com/JBL/unit/2403.html).

## 5. Bi-Radial and Optimized Aperture (1980 onward)

Keele's constant-coverage horn: each wall pair follows `y = a + b·x + c·xⁿ` (n about 4–6), set separately for the horizontal and vertical planes. The classic version has a diffraction slot behind the horizontal walls, fed by a short exponential section from the throat.

Patent: [US4308932A](https://patents.google.com/patent/US4308932A/en) (Keele, filed 1980). Background papers: Keele, "Optimum Horn Mouth Size" (1973) and "What's So Sacred About Exponential Horns?" (1975), on the [AES library](https://aes2.org/publications/elibrary-page/?id=1693).

| Model | Used in | Geometry | Coverage | Links |
|---|---|---|---|---|
| 2360A / 2365A / 2366A | 4675 cinema systems | Large format: long exponential throat, vertical diffraction slot, power-series bell | 90×40, 60×40, 40×20 | [JBL](https://jblpro.com/en-US/products/2360a-2365a-2366a-flat-front-bi-radial-constant-coverage-horns) |
| 2344 / 2342 | 4430/4435 and 4425 monitors | Smaller 1" Bi-Radials with near-square mouths | about 100×100 | [audioheritage](https://audioheritage.org/html/profiles/jbl/4430-35.htm), [4425 review](https://www.muzines.co.uk/articles/monitor-special-jbl-4425/12852) |
| 2380A / 2385A / 2386 | Pro | Flat-front 2" horns, molded foam. 2380A mouth 445 × 279 mm, depth 236 mm. | 90×40, 60×40, 40×20 | [2380A](https://www.fullcompass.com/common/files/7942-2380ASpecsSheet.pdf), [2385A](https://www.fullcompass.com/common/files/7944-2385ASpecsSheet.pdf), [2386](https://www.fullcompass.com/common/files/7945-2386SpecsSheet.pdf) |
| 2382A | Pro | Small-format flat-front horn, 2" throat | 120×40 | [JBL](https://jblpro.com/en/products/3817) |
| 2370A | Many 1980s–90s packaged systems | 1" flat-front, injection molded | 90×40 | [JBL](https://jblpro.com/en/products/2370a) |
| 2352 / 2353 / 2354 | Pro | Optimized Aperture: redesigned throat into Bi-Radial walls, so the mouth looks like a bow-tie from the front; 1.5" throat | 90×50, 60×40, 40×30 | [2352 sheet](https://www.fullcompass.com/common/files/7939-2352HornSpecsSheet.pdf) |
| 2392 / 2393 / 2394 | 2392: midrange horn in the 5672/5674 cinema systems | Large-format (2") Optimized Aperture horns | 90×50, 60×40, 40×30 | [JBL](https://jblpro.com/en/products/2392-90-x50-horn-2393-60-x40-horn-2394-40-x30-horn) |
| 2192 / 2193 / 2194 | Pro | HF horn mounted coaxially inside an Optimized Aperture mid horn | 90°, 60° or 40° H | [brochure](https://manualmachine.com/jbl/2193/2338307-brochure/) |
| Array Series 4890A–4894A | Array Series (about 1996–2000) | Die-cast Optimized Aperture horns in trapezoidal cabinets; the 4890A horn rotates | 60×40 to 90×35 | [manual](https://www.manualslib.com/manual/79348/Jbl.html) |
| SonoGlass Bi-Radials | Project K2 S9800, 4365, Synthesis 1400 Array (the 1400's mid horn is mounted vertically) | Cast SonoGlass horns with rectangular mouths | various | [K2 S9800](https://soundstageu.soundstagenetwork.com/equipment/jbl_k2_s9800.htm), [4365](https://support.jbl.com/on/demandware.static/-/Sites-masterCatalog_Harman/default/dw8978328c/pdfs/SC_JBL_093_JBL_4365_STUDIO_MONITOR.pdf), [1400 Array](https://www.stereophile.com/content/jbl-synthesis-1400-array-bg-loudspeaker) |

JBL's horn numbering scheme, where the last digit encodes coverage, is explained in this [Harman help article](https://harman.helpjuice.com/en_US/unified-horn-model-number-theory).

## 6. Asymmetric and defined-coverage horns

| Model | Geometry | Links |
|---|---|---|
| 4660 Defined Coverage (1983–84) | Skewed front to back: 110° toward the near end, 38° toward the far end, built for a rectangular room. | [patent US4580655A](https://patents.google.com/patent/US4580655A/en), [JBL sheet](https://jblpro.com/ko/site_elements/4660-information) |
| 2346 asymmetric Bi-Radial | Project Everest DD55000 (1986), mounted sideways so level stays constant along a listening line. | [audioheritage](https://www.audioheritage.org/html/profiles/jbl/everest.htm) |
| ScreenArray "Screen Spreading Compensation" horn (2384) | Coverage 90° H × +20°/−30° V. Narrows horizontally with frequency to offset a perforated cinema screen. | [4722 sheet](https://www.fullcompass.com/common/files/14687-4722specsheet.pdf), [US6466680B1](https://patents.google.com/patent/US6466680B1/en) |
| C221 / C222 "Dual Dissimilar Radiators" | Two different asymmetric HF horns stacked. | [audioXpress](https://audioxpress.com/news/harman-professional-announces-availability-of-jbl-c221-and-c222-two-way-screenarray-cinema-loudspeakers) |
| CWT128 Crossfired Waveguide | Split waveguide with two drivers aimed crosswise; 160° × 60°. | [JBL](https://jblpro.com/en/products/cwt128) |

## 7. Progressive Transition (about 2003 onward)

One mathematically continuous surface runs from a round throat to a square or rectangular mouth, with no diffraction slot. Spline control curves (6–10 of them) define it.

- **Tech note:** [JBL Tech Note Vol. 1 No. 31](https://goknight.com/content/documentation/tn_v1n31.pdf).
- **Likely patent:** [US7936892](https://patents.google.com/patent/US7936892), Werner, "Constant coverage waveguide". It describes a least-energy surface spanned by control curves. The patent never uses the name "Progressive Transition"; the link is inferred from the matching description.

| Variant | Description | Links |
|---|---|---|
| PT-F | Compact, rectangular | |
| PT-H | Rotatable, 12 × 12" | |
| PT-K mid-high | Small HF horn stacked above a larger mid horn in one molded part; used in the AE series | [AM6200/64 sheet](https://www.fullcompass.com/common/files/7984-AM620064SpecsSheet.pdf) |
| PD5000 | 24" rotatable mid waveguides | [Mix](https://www.mixonline.com/?p=94194) |
| AC18/AC28, VTX F-series, SRX900 point sources | Later products using the approach | [AC28](https://jblpro.com/en/products/ac28-26), [SRX900](https://jblpro.com/en/product_families/srx900-series) |

## 8. Image Control Waveguide (2013 onward)

A round throat opens to a rounded mouth. The wall has no straight lines, with dimples at top and bottom and "knuckles" at the sides. Coverage is set separately in the horizontal, vertical **and oblique** planes, so the coverage shape does not follow the mouth shape.

**Patents:**
- [US9386361B2](https://patents.google.com/patent/US9386361B2/en): Sprinkle, priority date 2012.
- [US9924249B2](https://patents.google.com/patent/US9924249B2/en): continuation.

JBL's pages still say "patent-pending". The tie to the ICW is inferred from the matching inventor, dates and dimple description.

| Product | Notes | Links |
|---|---|---|
| M2 Master Reference (2013) | D2430K driver, 120° × 100° | [JBL](https://jblpro.com/en/products/m2), [Mix design story](https://www.mixonline.com/technology/making-monitor-inside-look-how-jbl-developed-m2-and-re-ignited-its-studio-line-383733) |
| 3 Series / 3 Series MkII | Small version around a 1" dome | [Sound On Sound](https://www.soundonsound.com/reviews/jbl-306p-mkii) |
| 7 Series (705P/708P) | On a 1" compression driver | [JBL](https://jblpro.com/en/products/705p) |
| VTX M20/M22 | Stage monitors, 60° × 60° | [JBL](https://jblpro.com/en/products/vtx-m20) |
| PRX900, EON700 | Updated ICW horns | [PRX900](https://jblpro.com/en/product_families/prx900-series), [EON700](https://jblpro.com/en/product_families/eon700-series) |
| EON600 "fluted" ICW | Likely patent (inferred): [US9693141](https://patents.google.com/patent/US9693141), a tall aperture with fluted edges | |
| DIY open-source ICW | Community effort | [diyAudio thread](https://www.diyaudio.com/community/threads/open-source-image-control-waveguide.416280/) |

## 9. High-Definition Imaging (2015 onward)

A shallow rectangular mouth with diagonal creases running from the throat to the mouth corners (an X pattern). Coverage is defined in three or more oblique planes.

Patent application: [US20170055067A1](https://patents.google.com/patent/US20170055067A1/en), "Thin high performance constant directivity waveguide" (now abandoned). It names the HDI geometry explicitly and gives rectangular mouths of about 250 × 350 mm at 46 mm depth.

| Product | Notes | Links |
|---|---|---|
| 4367 (2016) | D2430K driver, 110° × 50° | [white paper](https://be.jbl.com/on/demandware.static/-/Sites-masterCatalog_Harman/default/dw256e242e/pdfs/JBL%204367%20White%20Paper.pdf) |
| 4349 | SonoGlass horn, D2415K driver | [JBL](https://global.jbl.com/bookshelf-speakers/4349.html) |
| 4309, 4329P | 1" versions | [4329P review](https://www.soundandvision.com/content/jbl-4329p-powered-studio-monitors-review) |
| HDI-1600/3600/3800 (2020) | Home speakers; rounded-rectangle mouth with edges bowed slightly inward | [audioXpress](https://audioxpress.com/news/jbl-announces-new-high-definition-imaging-high-end-speaker-series) |
| Synthesis SCL-2/3/4 | In-wall | [SCL-4 sheet](https://support.harmanaudio.com/on/demandware.static/-/Sites-masterCatalog_Harman/default/dw7c3b5e75/pdfs/TR02316_JBL_SCL-4_Spec_Sheet_V6_HR.pdf) |
| Summit Makalu / Pumori / Ama (2025) | Newest version | [Hi-Fi News](https://www.hifinews.com/content/jbl-summit-makalu) |

## 10. Elliptical Oblate Spheroidal (1998 to about 2010)

A shallow waveguide around a 1" dome, with an elliptical mouth wider than it is tall and an oblate-spheroidal flare. The LSR32 targeted ±30° H × ±15° V within 1.5 dB.

- **Products:**
  - LSR32 / LSR28P ([Sound On Sound](https://www.soundonsound.com/reviews/jbl-lsr32))
  - LSR6300
  - Studio L series, in cast aluminium ([review](https://hometheaterhifi.com/volume_13_2/jbl-studio-l-speakers-6-2006-part-1.html))
- **Patent:** none found from JBL. The geometry follows Geddes's oblate-spheroidal waveguide work ([US7068805](https://patents.google.com/patent/US7068805)).

## 11. Multi-source integrated waveguides

| Design | Geometry | Links |
|---|---|---|
| Radiation Boundary Integrator (VerTec VT4889, 2000) | Trapezoidal panels form the HF horn walls. The mid drivers radiate through foam-filled slots in the walls, and the panels' backs are contoured to load the mid cones. | [US7134523](https://patents.google.com/patent/US7134523), [VT4889 sheet](https://www.fullcompass.com/common/files/36445-VT48891SpecSheet.pdf), variant [US7324654](https://patents.google.com/patent/US7324654B2/en) |
| VTX V25 / A12 / SRX900LA | Later RBI generations; the A12 combines driver and waveguide in one part | [VTX brochure](https://goknight.com/content/documentation/JBLpro_VTX_Bro_web.pdf), [A12](https://jblpro.com/en/products/vtx-a12) |
| Precision Directivity PD700 | The HF horn sits inside the mid horn's mouth, and its outer skin forms the mid horn's flare | [US7236606](https://patents.google.com/patent/US7236606B2/en), [tech note](https://goknight.com/content/documentation/PD_HF_v1no29TechNote.pdf) |
| ScreenArray 3-way | Four cone mids feed one shallow multi-throat waveguide with vanes | [US7027605](https://patents.google.com/patent/US7027605B2/en), [family page](https://jblpro.com/en-US/product_families/screenarray-systems-3-way) |
| VLA, VRX932LA "Constant Curvature" | Line-array waveguides | [VLA white paper](https://goknight.com/content/documentation/VLA_White_Paper%20v%202.1_2010-07-01.pdf), [VRX932LA](https://www.fullcompass.com/common/files/4180-VRX932LASpecSheet.pdf) |
| Control 40 series coax | A conical waveguide for the tweeter, with the woofer radiating through openings in it | [rAVe](https://ravepubs.com/?p=51871) |

## 12. Cabinet-formed horns, reflectors and bass horns

| Design | Geometry | Links |
|---|---|---|
| Everest DD66000 / DD67000, K2 S9900 | The curved cabinet baffle forms the HF horn's side walls; molded SonoGlass top and bottom lips complete it | [DD67000 brochure](https://www.ambertech.com.au/Documents/brochures/JBL-Project-Everest-DD67000-Brochure.pdf), [K2 S9900](https://www.hifinews.com/content/jbl-project-k2-s9900-£28000) |
| Paragon D44000 (1957–83) | Folded bass horns, with a 375 driver on an H5038P horn aimed at a large curved refractor panel | [Wikipedia](https://en.wikipedia.org/wiki/JBL_Paragon) |
| Metregon C45 | Paragon-style reflector panel with direct-radiating bass | [AD](https://audio-database.com/JBL/unit/c45metregon.html) |
| Hartsfield (1954–64) | Folded corner bass horn | [radiomuseum](https://www.radiomuseum.org/r/lansing_hartsfield_d_30085.html) |
| C34 / C40 Harkness, C55 → 4520, 4530, 4550 / 4560 | Rear-loaded horns and front-loaded bins | [LF enclosure sheet](https://jblpro.com/en-US/site_elements/4508-4520-4530-4550a-4560a-en3-en5-en8-information) |
