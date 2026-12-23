# ExoDossier

**The evidence-synthesis layer for exoplanet discovery: a provenance-tracked identity graph that
reconciles the NASA Exoplanet Archive and ExoFOP, which disagree about the same stars and planets,
across TIC, TOI, CTOI and KOI identifiers, with Gaia DR3, HD and HIP names attached as
cross-identifiers. It feeds both candidate vetting and JWST/HWO target re-ranking.**

Everyone treats exoplanet catalogs as physics. This project treats them as a master-data problem.
The same star is a TIC number, a TOI, a CTOI, a KOI, an EPIC id, a Gaia DR3 source, an HD name — and
the catalogs *disagree* about its parameters and even about whether its candidate is a planet at all.
ExoDossier builds the crosswalk with **per-attribute provenance** (`source_assertion` for period,
radius, teff, disposition, ...), a **precedence-as-config** resolver, and an **auditable merge log** —
then exposes the disagreement as a product.

**One provenance graph, two products.** It is the same entity-resolution engine as the satellite
identity graph [Orbital Economy Intelligence](../space) — *same engine, different sky.* One reconciles
who owns which satellite across catalogs that disagree; this one reconciles which star hosts which
planet across catalogs that disagree.

## The verified-novel angle

Statistical vetting of transit candidates is crowded (ExoMiner, LEO-Vetter, RAVEN — non-LLM
classifiers). What does **not** exist is the *evidence-synthesis* layer: an open, provenance-tracked
reconciliation of the catalogs, and cited vetting dossiers built on top of it. Host-star cross-ID is a
known-hard problem, per-publication parameters genuinely conflict, and habitable-zone membership can
flip depending on which source you trust (Kane 2014) — yet nobody publishes the rank-order churn as a
function of provenance. That execution gap is the opening. *We never claim to "confirm" planets — RV
telescope time is the field's real bottleneck; our contribution is a better evidence layer and smarter
follow-up prioritization.*

## Wave 1 — the conflict report (built)

From one polite pull each of ExoFOP (TOI/CTOI) and the NASA Exoplanet Archive TAP (ps, pscomppars,
TOI, KOI cumulative), on July 15, 2026:

- **20,341 stars** and **23,031 candidates** resolved, with **76,534 crosswalk identifiers** and
  **684,210 source assertions** — every merge audited in `merge_log` (no silent merges).
- **Dispositions**: candidates that the catalogs judge differently. A planet to one is a candidate or
  a false positive to another; in the dramatic kind one catalog calls it a FALSE POSITIVE and another
  CONFIRMED (e.g. *Kepler-1517 b*, *TOI-1836 c*).
- **Planet radius**: planets whose radius differs by more than 10% between sources. A transit
  measures the planet against its star, so often the gap is the star's. The widest are fits that
  went wrong in automatic catalogs.
- **How sure each gap is**: every claim keeps the margin its source gives it, and the lists say how
  many sigma the two values are apart that the margins explain least. In NASA's own tables of
  December 22, 2026 that was 3 or more for one planet in seven on the radius list.

The site has today's counts (`/conflicts`, `/api/stats`). The first report, of July 15, 2026,
counted 3,274 (3 dramatic) and 3,614 by a wider rule, so its figures do not compare with them:
[`identity/disagree.py`](identity/disagree.py) says what no longer counts and why. Regenerate the
report with `make report` → [`docs/reports/conflict_report.md`](docs/reports/conflict_report.md).
*Nobody agrees on a planet.*

## Status

**Wave 2 in progress** — the light-curve pipeline (MAST / `lightkurve` download for a
long-period / single-transit target slice, detrend, multi-sector stitch, independent BLS/TLS transit
recovery, TRICERATOPS false-positive scenarios), with Parquet columnar storage. Later waves:
AI-orchestrated cited dossiers graded against TFOPWG dispositions (gold program), then the
dossier tools (`candidate_dossier`, `rerank_targets`) on the MCP server that already serves
`resolve_target`, `target_conflicts`, `search_targets`, `list_conflicts` and `catalog_stats`. See [`docs/SPEC.md`](docs/SPEC.md) for the full roadmap.

The pipeline's recovery results are on the site at `/lightcurves`, read from
`GET /api/lightcurves/summary`, `GET /api/lightcurves/results?limit&offset&sort&cohort` and
`GET /api/lightcurves/target/{candidate_id}` (spec:
[`docs/specs/lightcurves-wave2.md`](docs/specs/lightcurves-wave2.md)).

## The site and the API

A read-only FastAPI service (`api/`, every query parameterized and LIMIT-bounded) over the graph,
and a Vite + React + TypeScript SPA (`web/`) served from the same process, sharing one
instrument-style design with the satellite terminal (dark plate, Fraunces headings, mono data).
Live at <https://exo.vibcreates.com>.
The origin has one source of truth, `site.origin` in `web/public/seo-routes.json`;
`python scripts/set_origin.py https://new.domain` moves every copy of it (the static shell's
canonical, share tags and JSON-LD, this line) at once, and `tests/test_origin.py` fails while any
copy disagrees.

- **Overview (`/`)** — what changed across the retained archive snapshots: the confirmed list's
  growth, what the new planets look like and who found them, TESS follow-up verdicts, the
  candidate queue, the conflict corpus and the dramatic cases, then the graph under the hood.
- **Search (`/search`)** — find a planet by its name, its host's name or a TIC, TOI, CTOI, KOI or
  KIC number, however it is written: `Kepler-452b`, `TOI-700.02`, `51 Pegasi b` (the rules are in
  `api/spellings.py`, and the same ones open `/target/…` and answer the MCP tools). The planets and
  stars with a name of their own are found by it too: `Poltergeist` is PSR B1257+12 c.
  `scripts/collect_proper_names.py` reads those names from NASA's archive into
  `identity/proper_names.json`; run it again when the IAU has named more.
- **Target (`/target/:id`)** — one candidate and its host: the identifier crosswalk with links to
  the archives' own pages, what every source asserts about each attribute (the who-says-what table:
  each value with its paper, the claims drawn on one axis, all of it as a CSV file), where they
  disagree, and how each number moved from paper to paper. Any spelling opens it, and the page then
  takes the planet's own address.
- **Conflicts (`/conflicts`)** — the browsable corpus: disposition, planet-radius, orbital-period and
  host Teff disagreements, every row linking to the target. A field finds a planet or a host in a
  list, and the rows it leaves can be downloaded as CSV. A box narrows a list to the gaps that the
  published margins do not explain.
- **New papers (`/papers`)** — what the papers that NASA's archive took in over the last three
  months say of the planets: the numbers they changed, beside the paper before, the first ones they
  gave, and the planets they added. A planet's own page has its part of the list, and a feed reader
  gets the news of each day of release from `/papers.xml`. The rule is at the head of `api/papers.py`.
- **Famous planets (`/planets`)** — the planets people search for by name and what each archive
  says about them, and every planet that has a name of its own.
- **Light curves (`/lightcurves`)** — the pipeline's transit-recovery results, graded against the
  catalog period.
- **Follow-up (`/followup`)** — for a candidate you want to confirm from the ground, which tracked
  satellites cross its line of sight during your observing window, which of them are in sunlight
  and can leave a streak, and when the target is next up in a dark sky (joins the hosts to the
  satellite graph; illustrative, not operational). The address holds the forecast, so an observer
  can send it on.
- **Roman telescope (`/roman`)** — which of the catalogued stars the Nancy Grace Roman Space Telescope
  has already imaged, from its public files at MAST, and the planets it discovers as the Archive
  lists them (spec: [`docs/specs/roman.md`](docs/specs/roman.md)).
- **About (`/about`)** — what the conflicts mean, how they are computed, and whose data it is.

Endpoints: `/api/health`, `/api/stats`, `/api/stories`, `/api/search?q=`, `/api/target/{id}`,
`/api/conflicts?type=disposition|radius|period|teff&q&dramatic&min_sigma&limit&offset`,
`/api/conflicts.csv?type&q&dramatic&min_sigma`, `/api/papers`, `/api/attribution`,
`/api/lightcurves/*`, `/api/twoskies/*`, `/api/roman`, `/api/roman/sky`,
`/api/roman/targets?kind&limit&offset`, `/api/target/{id}/roman`. Every row that names a planet
carries `preferred_id`, the identifier to link by: the nightly rebuild numbers the candidates again,
so a `candidate_id` opens another planet the next day (in the web app `web/src/lib/planetLink.ts`
builds every such link). For crawlers, `/robots.txt` and `/sitemap.xml` (the
sections plus every named planet (confirmed, known or controversial) and every planet or host with a
recorded conflict, at its one canonical address; a sitemap index over `/sitemap-N.xml` past 45,000
URLs), and each
`/target/:id` is served with the planet's own title, description, canonical and JSON-LD. The
MCP server in [`mcp/`](mcp/README.md) exposes the same graph to agents as nine read-only tools.

CI (`.github/workflows/ci.yml`) runs ruff and the network-free unit tests, a Postgres 16 job that
migrates the schema and runs the full suite (tests marked `graph` need a built catalog and skip on
the empty database), and the web build. A last job builds the Docker image, starts it with its own
command on an empty database and runs the nightly's steps in it, because that image is what the
server runs.

The image brings the database up to date before it serves (`python scripts/migrate.py --wait 60`),
so `docker compose up -d --build` is the whole deploy. The first nightly refresh after it fills any
new tables, and pulls an Archive table again, however recent its last pull is, when the new version
asks for more of its columns. A database that cannot be migrated does not keep the site down: it is
served anyway, most pages fail until the schema is there, and the container tries again every five
minutes.
`/api/health` does not look at the database, so after a deploy check that
`docker compose logs exo-api | grep '!!'` prints nothing.

## Quickstart

```bash
make venv        # create the Python venv + install deps
cp .env.example .env   # DATABASE_URL points at a local `exo` db on the oei-db TimescaleDB container (port 5433)
make migrate     # apply db/migrations
make ingest      # polite, ledgered pulls (NASA Archive TAP + ExoFOP TOI/CTOI)
make build       # build the identity graph (crosswalk + assertions + merge log)
make report      # regenerate the conflict report
make test        # pytest (-W error), then `make lint`
```

An ingest refuses an answer that is not the whole table: an error page, a header with no rows, a
file cut off inside a row, or fewer than 90% of the rows of the last good pull. The feed's ledger row
then says `error`, `ingest_all.py` exits 1 after trying every other feed, the graph keeps the
previous snapshot and the next run asks again. When an archive's table really did shrink that much,
accept it once, by the endpoint named in the message:

```bash
EXO_ACCEPT_SHRINK=tap_ps python scripts/ingest_all.py
# on the server
docker compose exec -T -e EXO_ACCEPT_SHRINK=tap_ps exo-api python scripts/ingest_all.py
```

## Data sources and attribution

The public repo ships **code, schema, and derived aggregates/reports only — never raw catalog
dumps.** `data/` is gitignored. Each source keeps its own terms:

- **NASA Exoplanet Archive** (NExScI, IPAC/Caltech) — Planetary Systems (`ps`, `pscomppars`), TOI, and
  KOI cumulative tables via the IVOA TAP service. **U.S. Government work / public domain**; please cite
  the archive and its dataset DOI. <https://exoplanetarchive.ipac.caltech.edu/>
- **ExoFOP-TESS** (the TESS Follow-up Observing Program working group archive) — TOI and CTOI lists.
  Attribution required; cite ExoFOP-TESS and the relevant TFOPWG. <https://exofop.ipac.caltech.edu/tess/>
- **MAST** (the Mikulski Archive for Space Telescopes, STScI) — the list of the Roman Space Telescope's
  public exposures and their detector outlines. Roman data are public as soon as they are processed.
  The mission's
  [citation guidelines](https://roman-docs.stsci.edu/roman-acknowledgements-and-citation-guidelines)
  ask for the IDs of the observing programs; `/roman` lists them.

## Design notes

- 2026-10-16 — Type: Fraunces display layer over mono body, shared with orbital (decided 2026-10-16).
  Fraunces (SIL OFL 1.1) is vendored via `@fontsource-variable/fraunces` and bundled; it sets page
  titles, panel titles and hero stat figures only, while data, labels and tables stay mono.

## License

Copyright (c) 2026 Vibhav Gupta. Licensed under the **MIT License** — see [`LICENSE`](LICENSE).
MIT is deliberate: the goal here is scientific adoption, collaboration, and credit
(contribution + co-authorship), not commercialization. See [`LICENSING.md`](LICENSING.md).
