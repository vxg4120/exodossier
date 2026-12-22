# Spec: a share card per planet

**Status:** built 2026-12-22
**Repos touched:** exodossier

## Goal
A link to a planet previews with that planet. Until now every page previewed one screenshot of the
Overview from November, with counts that were out of date the next morning.

## What it does
- `GET /og/target/{ident}.png` draws a 1200 by 630 PNG for any identifier a planet page accepts:
  name, status, host, up to four numbers, where the sources disagree, which archives speak about it,
  and the planet to scale beside Earth. A planet without a measured or estimated radius gets its
  orbit beside Earth's; a false positive gets no figure, because there is no planet to draw.
- The page's head names the card in `og:image` and `twitter:image`, with alt text that says what the
  card shows.
- `GET /og/roman.png` is the Roman page's own: how many stars, planets and exposures, and the map of
  the Kepler field with the imaged stars lit. It keeps the site's card until there is an exposure.
- Every other page previews `web/public/og.png`, drawn by the same code (`scripts/make_og.py`). It
  has no number on it, so it does not go out of date.

## Decisions
- **Drawn on request, from the facts the head already caches.** No files to keep, nothing to
  refresh in the nightly. A card takes about 0.1 s; two are drawn at a time, and the last 64 are
  kept in memory.
- **The address carries the card's version** (a hash of what it says), so a preview is fetched again
  when a value changes and not after every rebuild. Copies may be kept for a day.
- **An estimate looks like one.** "Est. radius" and a dashed outline for a radius calculated from the
  mass, "Min. mass" for a minimum mass, `<` and `>` for limits. A limit is never drawn as a size.
- **When the database cannot be asked** the address redirects to the site's own card and is not
  cached.
- **Pillow, not a browser.** One new dependency, which brings its own FreeType, so the image needs
  no system library. The typefaces are cut to the weights used (`api/fonts/`, 108 KB, SIL Open Font
  License).

## Tests
`tests/test_share_card.py`: the wording, that no text leaves the card or covers another for the
longest names and widest numbers on record, the endpoint, and that the head and the endpoint agree.
The cards of all 19,948 planets and candidates in the graph were laid out once with the same check.
