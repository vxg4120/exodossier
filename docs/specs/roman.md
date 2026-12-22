# Spec: the Roman Space Telescope in the graph

**Status:** built 2026-12-22
**Owner:** Vib
**Repos touched:** exodossier

## Goal
The Nancy Grace Roman Space Telescope launched on 2026-08-30, and its science operations are planned
to begin on 2027-01-01. Its Galactic Bulge Time Domain Survey is predicted to find about 1,400
planets by microlensing (Penny et al. 2019) and 60,000 to 200,000 by transit (Wilson et al. 2023).
This graph was built around transits seen by Kepler and TESS: a period, a depth, a radius and a host
with a TIC number. This work makes it ready for what Roman publishes, and uses what Roman has
published already.

## What Roman data there is, as of 2026-12-22
- **Images:** public at MAST as soon as they are processed; commissioning data since 2026-12-08.
  MAST lists 15,448 imaging exposures, 15,096 of them calibrated.
- **Planets:** none yet in the NASA Exoplanet Archive. A planet Roman discovers arrives here with
  the Archive's tables, like every other planet, the night after the Archive lists it.
- **A candidate list** like Kepler's KOI table or the TESS TOI list: none exists. When the mission
  publishes one it needs a loader of its own; nothing here guesses at its shape.

## Architecture decisions
- **Three kinds of claim are not measurements, and never count as a disagreement.** Most planets
  found by microlensing have a mass and no radius; the Archive fills the radius in from the mass and
  cites it "Calculated Value". 1,557 of the composite table's 6,438 radii are that. A claim now
  carries a `qualifier`: `calculated`, `msini` (a minimum mass), `upper_limit` or `lower_limit`.
  The resolver prefers a measurement to an estimate and an estimate to a limit, whatever the
  source, unless a limit of a source that comes first rules the number out (Kepler-323 b: 684 Earth
  masses in 2014, less than 3.9 in NASA's composite table); the conflict counts ignore all four; the
  site says which it is showing.
- **Mass, orbit size, stellar mass, distance and how a planet was found are columns now.** They are
  what a microlensing planet is known by. They are shown, not flagged as conflicts: one event often
  fits more than one solution, and those can lie a factor of two or more apart.
- **A host without a TIC number keeps its star's values.** All but a few microlensing hosts have
  none, and star claims were joined by TIC only.
- **What Roman has imaged is a statement about position.** `star_roman` lists the catalogued stars
  whose catalog position falls inside a detector's published outline in a public, calibrated
  exposure. It does not promise that the star is usable there: it may be saturated, masked or at an
  edge.
- **Outlines are read from MAST, not computed from the pointing.** The published detector layout
  moved by up to 20 arcsec during commissioning, so a fixed model would put stars near an edge on
  the wrong side of it. An outline is read once per pointing (position to 2 arcsec, angle to 0.1
  deg, UTC day), only where a catalogued star is within reach, and again when MAST reprocesses the
  exposure it came from. It is the calibrated image's outline, which has been aligned to Gaia's
  stars: MAST lists the raw file under the same name, with an outline up to 9 arcsec away. Sharing
  one costs little: 12 stars, all within 1 arcsec of a detector's edge, have a count that is 1 to 13
  files out among hundreds.
- **The Roman tables are filled a little at a time and never rebuilt.** They are not `raw_*`
  snapshots, so the prune leaves them alone, and nothing in them points at the graph, which is
  renumbered every night. `star_roman` is derived and is refilled at the end of the rebuild.
- **Coronagraph data are left out.** The counts are of stars inside wide-field images; the
  coronagraph's files would need a match by target, not by outline. They do show a star of this
  catalog already: on 2026-12-22, 877 public files, the first of 2026-10-18, were of 11 UMi. Its
  planet is not what they show: it orbits about ten times too close to the star for the instrument.
- **Positions are not moved forward.** A star is looked for where its catalog puts it, whatever that
  catalog's epoch. Most have moved by an arcsecond or two at most since; a detector is 450 arcsec
  wide, so only a fast star at the very edge of a frame can come out wrong.
- **A confirmed planet is one on NASA's list**, like the number on the Overview. The TESS and Kepler
  lists call 64 more confirmed or known (2026-12-22); they are in the catalog, not in this count.
- **The map shades sky only near catalogued stars.** Outlines are read only there, so the shading
  under the bulge stars is not all the sky Roman has seen. It is drawn from one outline for every 4
  arcmin of sky, which keeps 99% of the area at a third of the size.

## How it runs
`ingest/roman.py` adds two loaders to `scripts/ingest_all.py`, after the six catalogs:
1. `roman_exposures` reads the list of exposures for one detector (WFI01). The first run reads all of
   it; later runs ask for files made since the last one, compare their count with MAST's own, and
   read the whole list again when the two differ.
2. `roman_footprints` reads the outlines of the pointings that still need them, 60 visits a request,
   and commits after each. The first run takes about 8 minutes; a normal night takes under one. The
   18 detectors of an exposure are calibrated one by one, so a pointing that lacks some is asked for
   again until its file is 30 days old.

`identity/roman.py` fills `star_roman` at the end of `scripts/build_graph.py`.

A bad night costs only that night. An answer from MAST that is empty, stops short, lacks a column, or
has lost over 100 and over a tenth of the public exposures held is an error: nothing is changed, the
nightly tells the owner, and the next one asks again. If `star_roman` cannot be filled the graph is
rebuilt all the same, and the pages go on showing the last coverage.

Pages: `/roman`, and a panel on each planet's page whose star Roman has imaged. API: `/api/roman`,
`/api/roman/sky`, `/api/roman/targets`, `/api/target/{id}/roman`. Agent tools: `roman_coverage`,
`roman_targets`, `roman_exposures`.

## What needs a person
- `MILESTONES` in `api/roman.py` is a hand-written list with a source for each date and the day it was
  last read (`MILESTONES_AS_OF`). A planned date stays "planned" until somebody checks that it
  happened, and a test fails if the list says otherwise. The mission calls its season dates subject
  to change.
- If the alert names `run_roman_exposures` night after night and the ledger says "MAST's list lacks
  … nothing was changed", look at MAST. When the files really are gone, accept the shorter list with
  `DELETE FROM roman_exposure;`. The next run then reads the whole list and keeps the outlines that
  still apply; until it and the rebuild have run, `/roman` counts no exposures.
- When the mission publishes a list of candidates, write a loader for it and decide its place in
  `identity/precedence.yml`.
- When the Archive credits its first planet to Roman, check the facility name it uses:
  `api/roman.py` recognises any that contains "Roman Space Telescope".
- `SPACECRAFT_PATH` in `api/roman.py` is the spacecraft's address on the sister site. The number is
  that site's own: open the link after its catalog is rebuilt.

## Sources
- Commissioning data and their caveats:
  <https://roman-docs.stsci.edu/roman-news-hub/roman-commissioning-datasets>
- Data access and the start of science operations:
  <https://roman-docs.stsci.edu/roman-news-hub/roman-data-access-faq>
- The first two years' schedule: <https://roman-docs.stsci.edu/roman-community-defined-surveys/roman-observations-in-the-first-two-years-of-science-operations>
- The bulge survey: <https://roman-docs.stsci.edu/roman-community-defined-surveys/galactic-bulge-time-domain-survey>
  and <https://roman.ipac.caltech.edu/page/gbtds>
- The predicted yields: Penny et al. 2019 <https://arxiv.org/abs/1808.02490> and Wilson et al. 2023
  <https://arxiv.org/abs/2305.16204>
- How to credit the mission:
  <https://roman-docs.stsci.edu/roman-acknowledgements-and-citation-guidelines>
