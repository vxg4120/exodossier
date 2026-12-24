# Spec: Landing stories for Orbital and ExoDossier

**Status:** active
**Owner:** Vib
**Repos touched:** space (web/, api/), exodossier (web/, api/)
**Branch:** `landing/stories-20261016` in both repos (worktrees `space-wt-stories`, `exodossier-wt-stories`)
**Last updated:** 2026-12-22

## Goal
Vib asked for landing pages that "use the data to tell stories of what's happened/happening
recently and other interesting summary stats laid out in a more easily digestible way." Today both
Overview views open on resolver internals (coverage, crosswalk rows, merge events, the ingestion
ledger). A visitor who doesn't know the project can't tell what happened in orbit or in exoplanet
science this month. The new landing leads with a short written dispatch and a handful of story
panels, each one a headline sentence computed from the data, one chart or list, and a one-line
note on how the numbers were made. The existing technical panels stay, below a divider, as
"Under the hood".

## Architecture decisions
- 2026-10-16 (Claude): **One new read-only endpoint per app, `GET /api/stories`**, returning every
  story block in one payload, cached with each app's existing cache (`api/cache.py` WarmCache in
  space, RefreshingCache in exodossier, warmed at startup). Rejected: one endpoint per story
  (more round trips, more cache registrations, no gain since the data moves twice a day).
- 2026-10-16 (Claude): **`/api/stats` is untouched in both apps.** vibcreates.com reads it through
  Caddy `/live/orbital` and `/live/exo`, and `tests/test_api_stats.py` pins its keys.
- 2026-10-16 (Claude): **Headlines are computed server-side as numbers, and phrased client-side.**
  The API returns the facts (counts, dates, names); the SPA turns them into sentences, so copy
  changes never need an API deploy.
- 2026-10-16 (Claude): **Orbital constellations are keyed by resolved operator, not by name
  pattern.** Satellite names mix cases and formats across SATCAT and GCAT, so `ILIKE 'STARLINK%'`
  undercounts badly (499 vs 10,656). Operator display names (e.g. "Shanghai Yuanxin Weixing Keji
  YG" shown as "Qianfan (Shanghai Spacecom)") are a presentation map in the SPA. Exception:
  the reentry panel's "first-generation Starlink" count uses the name prefix `Starlink V1.0`,
  which is how GCAT names that cohort; it is labelled as a name match.
- 2026-10-16 (Claude): **Exo change stories diff the retained raw snapshots.** The exo graph is
  rebuilt from scratch every night, so it has no history; the raw_* tables keep the first OK run of
  each month plus the newest three (scripts/prune_snapshots.py). Runs are looked up dynamically
  by date, never hard-coded ids.

## Constraints
- Read-only. No migrations, no writes, no change to ingest, nightly, Caddy or `/api/stats`.
- Don't touch the box. No deploy, no `docker compose` on the box; Vib reviews first.
- Keep each app in its current type system. Orbital: Fraunces narrates, mono testifies. Exo:
  all mono today, and space-7e is adding a Fraunces heading layer on
  `design/serif-headings-20261016`; this branch adds **no new font-family rules and no theme
  token changes** in exo. Reuse existing classes and tokens; new CSS goes in a clearly marked
  "Stories" block at the end of theme.css.
- Keep the tour anchors (`data-tour="stats"`, `"conflicts"` in orbital; `"stats"`, `"dramatic"` in
  exo) or update `lib/tour.ts` in the same commit so every step still finds its target.
- No new npm dependencies. Recharts stays out of the initial orbital bundle; charts are
  hand-rolled SVG or CSS bars like EnvironmentStrip and CongestionHeatmap.
- New copy: plain full sentences, no em or en dashes, no dropped connective words, no hype
  ("staggering", "explosive"). Every number on the page comes from the API.
- Honest about lag: the current month is marked partial; payloads whose owner is still only a
  country code (operator_class IS NULL) are counted as "awaiting company attribution", never
  silently dropped or guessed.
- Works at 390 px wide with no horizontal page scroll; respects reduced motion.

## Interfaces & dependencies

### Orbital `GET /api/stories` (space/api/routers/stories.py, WarmCache name `stories`)
```
{
  as_of: "YYYY-MM-DD",                    // max(finished_at) of ok ingest runs, UTC date
  launches_monthly: [{month: "YYYY-MM", launched: int, reentered: int, partial: bool}],  // 13 months, PAYLOAD only
  last_30d: {launches: int, payloads_launched: int, payloads_reentered: int},
  recent_launches: [{launch_key, date, lead_name, payloads, objects, owner, owner_attributed: bool}], // 10 newest launch groups
  reentries: {window_days: 30, payloads: int, starlink: int, starlink_v1: int,
              notable: [{name, date, launched, owner}]},     // 8 newest non-Starlink payload reentries
  constellations: [{key, operator, in_orbit_now, added_12m,
                    series: [{month: "YYYY-MM", in_orbit: int}]}],   // 24 month-ends
  attribution: {pending_payloads: int, since: "YYYY-MM-DD", complete_through: "YYYY-MM"},
  active_fleet: {total: int, top: [{operator, n, pct}], other: int},   // ACTIVE payloads via mv_latest_satellite_status
  storms: [{day, level, kp_max}]          // NOAA G1+ days, last 120 days, newest first
}
```
Launch groups use `oei_launch_key(cospar_id)` (migration 0013). Constellations: SpaceX, Eutelsat
(OneWeb), Amazon (Kuiper), Shanghai Yuanxin Weixing Keji YG (Qianfan), Zhongguo Weixing Wangluo
Jituan YG (Guowang). `complete_through` is the newest month in which at least 80% of launched
payloads have an owner with a non-null operator_class; constellation series stop there.

### Exo `GET /api/stories` (exodossier/api/routers/stories.py, RefreshingCache, warmed in lifespan)
```
{
  as_of: "YYYY-MM-DD",                              // the older of the two sources' newest snapshots
  confirmed: {series: [{date, count}],              // one point per retained pscomppars snapshot
              baseline_date, added_since_baseline, removed_since_baseline,
              newest_more,                          // planets not in newest that have its last date
              newest: [{pl_name, host, facility, radius_re, radius_qualifier, period_days,
                        period_qualifier, first_seen}],   // up to 12, newest first; a qualifier is
                                                // null for a measurement, else calculated |
                                                // upper_limit | lower_limit
              sizes: [{bin, count}],                // planets added since baseline, by measured radius
              facilities: [{facility, count}],      // planets added since baseline
              records: {smallest, shortest_period, longest_period}},  // among planets added since baseline
  toi_verdicts: {from_date, to_date, transitions: [{from, to, count}],
                 demoted: [{toi, tic_id, from, to}]},   // CP or KP that became FP/FA, all of them
  toi_verdicts_month: {from_date, to_date, transitions: [...]},   // vs the first snapshot of this month
  toi_mix: [{disposition, count}],                  // TFOPWG disposition in the newest snapshot
  toi_alerts_monthly: [{month, count}],             // "Date TOI Alerted (UTC)", 15 months
  papers: {as_of, since, changed, changed_planets, unexplained, first, new,   // counts of /api/papers
           largest: [...]}                          // the four planets whose numbers moved the most
}
```
`papers` is what the papers of the last 90 days say, in short (`api/papers.py`; `as_of` is null
until a pull has brought the days of release).
A row of `newest` also has `last_absent`, the last snapshot without the planet, and `released`, the
day the Archive released it as confirmed: the first of its dates from `last_absent` to
`first_seen`. The list is ordered by `released`, or by `first_seen` where that is null, because the
pull did not carry the dates (none did before 2026-12-22) or none of them is from that interval.

Radius bins: Earth-size < 1.25 Re, super-Earth 1.25 to 2, sub-Neptune 2 to 4, Neptune-size 4 to 6,
giant >= 6, no measured radius. Since 2026-12-22 a radius the Archive calculated from the mass, or a
limit, is in the last bin and cannot be the smallest planet on record; a period that is a limit
cannot be the shortest or the longest year.

## Edge cases
- A source with fewer than two retained snapshots: exo change blocks return empty transitions and
  the SPA hides that panel rather than showing zeros as if nothing happened.
- The newest TOI snapshot can carry a blank disposition: shown as "no disposition yet".
- Recent launch groups whose payloads are attributed only to a country show the country with an
  "awaiting company attribution" marker.
- Planets in pscomppars that disappear between snapshots (2 did on Oct 1) are counted as
  `removed_since_baseline`, not hidden.
- Launch dates in the current month: `partial: true`, drawn hatched or faded with a label.

## Acceptance criteria
- [x] space: `curl -s localhost:8600/api/stories | jq 'keys'` lists every key above, against the
      live DB through the read-only tunnel; cold compute under 5 s.
      Checked 2026-11-13: https://orbital.vibcreates.com/api/stories lists every key above (the
      tunnel is retired), and _build_stories in a fresh read-only process on the box takes 0.85 s.
- [x] exodossier: same for `localhost:8700/api/stories`; cold compute under 5 s.
      Checked 2026-11-13: https://exo.vibcreates.com/api/stories lists every key above, and
      catalog_stories in a fresh read-only process on the box takes 0.40 s. The 9 s figure from
      October was measured through the laptop tunnel.
- [x] `/api/stats` response keys unchanged in both apps (`tests/test_api_stats.py` passes in space).
      Checked 2026-11-13: the live /api/stats keys are unchanged in both apps, and
      tests/test_api_stats.py passes against the scratch database (its graph-dependent case skips on
      an empty graph, as it does in CI).
- [x] space: `ruff check .` clean; `pytest -q -W error -m "not db"` passes; new tests for
      `/api/stories` (shape test with the `db`/`graph` markers, plus DB-free tests of any pure
      helpers).
      Checked 2026-11-13: ruff is clean, pytest -q -W error -m "not db" gives 294 passed and 5
      skipped, and the stories tests exist with the db and graph markers beside DB-free tests of the
      pure helpers.
- [x] exodossier: `ruff check .` clean; new DB-free cache test for stories in the style of
      `tests/test_landing_cache.py`; `pytest -q -W error` passes for every test that doesn't need
      a DB.
      Checked 2026-11-13: ruff is clean, the DB-free suite gives 122 passed, and
      tests/test_stories_cache.py is the DB-free cache test.
- [x] `pnpm -C web build` passes in both repos (strict tsc plus vite).
      Checked 2026-11-13: pnpm build (tsc -b and vite build, both strict) passes in both repos.
- [x] Mock mode works: `VITE_API_MOCK=1` serves a new `fixtures/stories.json` in both SPAs.
      Checked 2026-11-13: both SPAs import fixtures/stories.json in web/src/api/client.ts and serve
      it when VITE_API_MOCK is 1.
- [x] At 1280 px and 390 px the landing renders every story panel with live data, no horizontal
      page scroll (`document.documentElement.scrollWidth <= innerWidth`), no console errors.
      Checked 2026-11-13 with Playwright on both live landings at 1280 and 390 px: every story panel
      renders with live data, scrollWidth never exceeds innerWidth, and there are no console errors.
- [x] Tour: every step's selector resolves on `/`.
      Checked 2026-11-13: every element step of the tour resolves on / in both apps (orbital: stats,
      nav, conflicts and resolver; exo: stats, dramatic, nav and followup).
- [x] `grep -nP '[\x{2013}\x{2014}]'` finds no en or em dash in any line this branch adds.
      Checked 2026-11-13: neither merge (space b9bccdf, exodossier 2fed917) adds a line with an en
      or em dash.

## Open questions
- Vib: should the old technical panels stay on the landing under "Under the hood", or move to an
  About/Method view? (Default: stay, below the stories.)
- Vib: the vibcreates.com root page could later read one or two story headlines through new
  `/live/*` routes. Out of scope for this branch.

## Decision log & lessons learned
- 2026-10-16 (Claude) Since mid-July nearly every newly launched payload is owned in the graph by
  a country-level operator (operator_class NULL, e.g. "United States") because GCAT attributes
  companies about three months late. Any "who launched what" or constellation-growth number must
  stop at `complete_through` or show the pending count, or SpaceX looks like it shrank (10,774 in
  July to 10,656 in October in a naive count).
- 2026-10-16 (Claude) Exo has no disposition history table; the retained raw snapshots are the only
  history (2026-07-15 baseline, the first of each month, and the newest three daily pulls).
- 2026-10-16 (Claude, exo) The exo payload carries a few keys beyond the spec, all additive:
  `confirmed.series[]` points also have `added`/`removed` versus the snapshot before (null on the
  first); `confirmed.removed` names the departures with `last_seen`; `confirmed.month_baseline_date`
  and `added_since_month` back the dispatch's "N of them since October 1"; `toi_alerts_monthly[]`
  rows have `partial`. Transition codes are the TFOPWG codes, `null` for a TOI with no disposition,
  and the sentinels `NEW` / `DROPPED` for a TOI missing at one end. "This month" is measured from the
  first retained snapshot of the newest snapshot's month, or from the snapshot before when the
  newest is that first one (the morning of the 1st), so the window is never empty by construction.
- 2026-10-16 (Claude, exo) Departures from pscomppars are not always retractions: on Oct 1
  "CD-35 2722 b" left as "CD-35 2722 B b" arrived (a rename), and WASP-126 c left the list. The
  page names them and says so. Blank TFOPWG dispositions are NULL in raw_exofop_toi; compare with
  IS DISTINCT FROM. TOIs 7711.01 and 7713.01 have been blank since July 15, so they are not new.
- 2026-10-16 (Claude, exo) The existing disposition hues fail colour-blind separation (validator:
  deutan dE 5.2 confirmed vs ambiguous, normal-vision dE 14.9 known vs confirmed). Token changes are
  out of scope, so every disposition mark is keyed by a glyph badge and false alarms are striped.
- 2026-10-16 (Claude, exo) /api/stories costs about 150 ms of server execution with warm buffers
  (nine queries); through the SSH tunnel the wall time is 4 to 6 s and spikes past 15 s when the
  tunnel itself is slow (6.9 s to connect, 3.1 s for `select 1` in one run). The first run after a
  cold buffer cache took 9 s. Warmed in the lifespan, so visitors never pay it.
- 2026-10-16 (Claude) Constraint revised after space-7e merged the Fraunces heading layer to exo
  main (f3cbe6f): the branch was rebased onto it, and new headline sentences and hero numerals use
  `var(--font-display)`; data, labels and tables stay mono. Still no token changes.
- 2026-10-16 (Claude) pscomppars fills `pl_rade` from a mass-radius relation for planets that
  were not seen to transit, so the size bins mix measured and estimated radii; the panel says so.
  Most of the 55 new "giants" since Jul 15 are TESS transits (35), but microlensing and RV planets
  (KMTNet, MOA, OGLE, Keck, Gaia) carry estimated radii. *Superseded on 2026-12-22: the pull now
  carries the Archive's citation for each value, so the bins hold measured radii only and the rest
  are counted under "No measured radius" (docs/specs/roman.md).*
- 2026-10-16 (Claude, exo review fixes) `/api/stories` is the first API reader of the raw tables,
  so docs/specs/raw-retention.md now names it: the monthly keepers must stay and `KEEP_LATEST`
  must stay at 2 or more, both pinned in tests/test_prune_snapshots.py. A refresh that finds a
  source with no snapshot, or a newest snapshot that reads as empty (a TRUNCATE committed
  mid-refresh), raises `SnapshotsUnavailable`, so the cache keeps its payload; only a cold start
  with nothing cached answers with the empty payload, uncached. The compute reads in one
  REPEATABLE READ transaction, so the nightly DELETE cannot split it. Both raw tables allow NULL
  and duplicate keys, so every query drops NULL `pl_name`/`toi` and keeps one row per name per
  run (lowest `raw_id`), and two OK pulls on one UTC date collapse to the newer one. The live
  payload was identical before and after these changes.
- 2026-12-22 (Claude, exo) "First seen" was the date of the oldest retained snapshot that lists a
  planet. Between the first of the month and the newest three pulls nothing is retained, so that
  date moved forward every night: planets NASA had released on Dec 3, 10 and 17 were all "First
  seen Dec 20" on Dec 22, and would have read Dec 21 the day after. The list now shows and sorts by
  the Archive's own `releasedate` (from the `ps` pull, over a planet's 'Published Confirmed' rows
  only: most TESS planets also have an older row from when they were candidates). A date counts
  when it lies between the last snapshot without the planet and the first with it. Taking the
  earliest one gave 14, 20, 24, 73, 23 and 19 arrivals for the intervals in which the snapshots
  counted 14, 21, 23, 76, 23 and 16. NASA's news page explains the difference: KOI-319 b joined on
  Aug 20, but a paper on it had been entered as confirmed in 2016; TOI-4499 b, TOI-5493 b and
  TOI-5968 b joined on Oct 8 and carry a Dec 3 date since a correction; and HD 114082 b, on the
  list for years, carries a Sep 3 date for the same reason. The Archive releases about once a week,
  many planets at a time, so the 12-row cut usually falls inside one day; the page then says how
  many more that day had.
- 2026-12-22 (Claude, exo) `as_of` was the newer of the two sources' newest snapshots, so a feed
  that had stopped would have passed for current. It is the older one now, and the TOI panel names
  the date of its own snapshot.
