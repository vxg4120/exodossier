# Exo identity follow-up plan

Spec: `docs/specs/audit-followup-20260917.md`.

- [x] Isolate from released source a7259d6 and define the identity boundary.
- [x] Reproduce distinct-TIC name collision in a disposable local fixture database.
- [x] Correct the common identity keys and all consumers without changing raw records.
- [x] Run covering tests, evaluate compatibility with existing twin behavior.
- [x] Commit, run independent read-only verify, resolve verified findings.
- [x] Record final source/test state and parent release handoff; no deployment by Codex.

## Review
Source verification complete through `ced85b5`: 40 local tests, ruff and diff checks
pass. Independent review resolved two reproduced P2s and ended with no new findings;
10 pure tests plus numeric boundary probes independently passed. See
`tasks/exo-followup-report.md` for evidence, PG14 schema limitation, accepted synthetic
budget, and final exact verdict. Private PostgreSQL stopped. Parent will send the
release handoff; no production access, push or deployment was performed here.

# Look-and-feel and consistency batch, 2026-11-04 (Vib: "keep going … check for bugs,
# check for inconsistencies … make it really, really good")
Owner: session faraday. Both apps built in fixture mode and screenshotted on every route at
1440 and 375 px; measured with Playwright, not eyeballed.
- [x] A. Top bar: "Conflict Explorer · Read-only" ran 26 px past the brand column's border at
      every desktop width (sub-line 203 px of text in a 177 px box). --rail-w 210 -> 244 px,
      the width orbital already uses for the same reason.
- [x] B. A colophon under every view, as on orbital: freshest pull from the ingest ledger, the
      archives the data belongs to, the about page, the corrections channel.
- [x] C. API client: the 30 s request timeout orbital has (a request the API never answers now
      ends in Retry, not an endless skeleton), one fetch path for /api and /api/twoskies, and
      a readable message for a body that is not JSON (the Follow-up view showed
      "Unexpected token '<'" when the API was down behind a proxy page). 4xx detail text from
      the API passes through to the visitor.
- [x] D. Tests: mcp==1.14.1 no longer imports beside the current pydantic (its private
      _typing_extra helper is gone), so `import mcp` failed and test_mcp_server could not even
      collect. Bounded to mcp>=1.30,<2 (2.x renames FastMCP). Ported orbital's `graph` marker
      and skip-on-empty conftest: on a migrated, empty database the suite now skips 34 and fails
      0 (it failed 13 before); test_api_* modules no longer probe the database at import time;
      test_marker_hygiene.py is the tripwire; test_pipeline importorskips the Parquet engine.
- [x] E. CI: .github/workflows/ci.yml (ruff + network-free unit job against a closed port, a
      Postgres 16 db job with migrations and the full suite, a pnpm build job).
Gates: ruff clean; full suite on the local empty graph 0 failed; `-m "not db"` against a
closed port all passed; `pnpm build` clean.
- [x] F. Fixture mode covers every view now: fixtures/lightcurves.json (twenty graded TOIs across
      the three cohorts) and fixtures/twoskies.json (targets, the congestion field, one canned
      Kitt Peak forecast) served by the mock clients. Rendering them exposed a live bug: the
      Follow-up "Largest operator" tile divided every payload SpaceX ever flew by the tracked LEO
      population (~113% of LEO). The top-operators query now counts on-orbit payloads only
      (decay_date IS NULL) and the tile reads as a share of tracked LEO, clamped at 100.
- [x] G. vitest (3.x, the line that runs on Vite 5) with 22 unit tests over lib/format (the
      significant-figure fmtNum), seo (route table vs App.tsx, canonical case and slash rules)
      and States.visitorMessage; the CI web job runs them before the build.
- [x] H. README: the site's views, the API endpoints, the MCP server that already exists (the
      roadmap called it a later wave), and CI.
- [x] I. Phone nav strip and stat strip follow orbital's rules: the 00-05 indices go under 560px,
      links tighten (three views fully visible at 390px instead of two), the right-edge fade is a
      fixed 40px band and the last view and last stat chip get room to scroll out from under it
      (measured: last link's right edge meets the fade start exactly, as on orbital).
- [x] J. Web audit (an independent read of every view, component and helper; 23 findings, each
      re-verified before the fix): the Follow-up forecast stayed on screen under another
      target's hint line after a target or input change (it clears on any change now); "Run
      forecast" threw an uncaught RangeError on an empty start date (a readable message now);
      fmtNum's three significant figures rounded a 5,842 K host to "5,840" and a BJD epoch to
      "2.46e+6" (four figures, fixed notation up to 1e9, coordinates at four decimals); the
      site's own search example "TIC 278892590" returned nothing because identifiers are stored
      bare (the API and the mock strip the catalog prefix; LIKE metacharacters are literal);
      About quoted the live radius count (3,611) as the frozen report's (3,614); conflict and
      light-curve tabs carried no aria-pressed; table rows deep-linked with no real link (the
      candidate cell is a Link now); tab changes fetched the old page offset first; the
      disagreement flag was colour-only; an unmapped disposition read as a dash instead of the
      source's own words; an empty cohort on a populated server read "no results on this
      server yet"; a cold-start stories payload rendered "0 confirmed planets"; "50 hits" was
      the cap, not the count; the pager used the browser locale; the client canonical was not
      percent-encoded (it disagreed with the server's); fmtDayShort threw on a missing date;
      the heatmap caption counted undrawn bins; the colophon's About link reloaded the app;
      spread_pct and orbit heights rendered unformatted; About's prose used h2 under an h2.
- [x] K. API audit (both services): /api/target/² and the MCP resolve tools raised on a
      unicode digit that str.isdigit() accepts and int() rejects (ASCII digits only now, and
      the MCP tools return their error dict); /api/twoskies/passes answered 500 for an ISO
      instant at the calendar's edge (OverflowError) and accepted a start centuries away
      (422 beyond ten years); its time grid could reach 721 points over the real LEO catalog
      (~1.5 GB per request; capped at 241 by coarsening the step, velocities dropped, two
      propagations at a time); an empty catalog was cached for the whole TTL and every
      request at expiry rebuilt its own copy (single-flight, empty never cached); MCP
      list_conflicts/search_targets passed limit and offset to SQL unchecked; offsets above
      int8 reached Postgres as NUMERIC and failed; the server canonical for "/target/TOI-1836
      b" carried the raw space while the client's carried %20; a matched route marked noindex
      would have shipped a canonical; bad input answered 400 on some routes and 422 on others
      (422 everywhere, tests moved).

- [x] L. Adversarial review of the branch itself (three independent refuters per finding; what
      survived, exo's share): a forecast still in flight when the query changes is dropped
      when it lands instead of shown under the new selection (a request nonce); the client
      decodes a matched id once before encoding it (an encoded pathname was encoded twice) and
      the server encodes exactly as encodeURIComponent does, with tests on both sides; the
      slot that bounds concurrent /passes requests also brackets the per-step geometry and
      each (nsat × nt) plane is freed before the next is built, so the bound holds for memory
      as its comment claimed; the graph mark moved from module level onto the catalog spot
      checks so the contract and error-path tests (and a new one for the MCP server's
      limit/offset validation) run on CI's empty graph; pyarrow ships with the ingest
      requirements; the Follow-up test instant is the same calendar instant in the current
      year, inside the ten-year bound; the CI header says three jobs and the duplicated -q no
      longer hides pytest's tally.
- [x] M. Design pass (21 items from a ranked plan scored by two reviewers for look, feel and
      consistency across both apps, in three batches; then an independent verifier measured
      every item against a build of the base commit, two fix rounds closed what it found, and
      a parity pass aligned the orbital app to this one on every shared point; everything
      measured with Playwright at 1440, 1024, 390 and 360 px; the final sweep of 13 routes x
      2 widths has scrollWidth == clientWidth, no console errors and one h1 per page). Lists
      reload in place: useApi({ keep, keepKey }) keeps the Conflicts and Light curves lists
      mounted and dimmed while a page loads (focus and scroll hold), a tab or cohort switch
      shows the loader (a kept page had rendered under the new tab's columns for the whole
      fetch), a failed reload's Retry shows the loader, the pager's end buttons are
      aria-disabled so landing on page one keeps the focus, and a page past the end reads
      "Nothing on this page" instead of "41–40 of 3,274" (8 vitest cases). Phones: the top
      bar is one 79 px row at 360 (the clock pushed the help button onto a second row,
      115 px); the conflict and light-curve tables pin their first column and keep 38 px rows
      (one row was 177 px tall, the page 5,444 px long) and the note column wraps to two
      lines at most on tablets; tab strips fade where they scroll ("Host Teff 1,083" was
      off-screen), to 1024 px where the rail still cut "Discovery slice" flush; the
      congestion heatmap sizes its cells to the panel; focus rings draw inside their
      scroller and the pinned first cell paints its share; the search, date and select
      fields are 16 px; colophon and table links are 37–40 px tall on touch screens. Tablet:
      panel heads wrap to a one-line title over a right-aligned meta at 1024. Type: conflict
      counts are Fraunces like the stat value that shows the same figure; story headlines
      step to 19 px; display titles on a 1.15 line-height; 72ch / 48ch measures; citations
      and units 11 px; About's sub-heads are the micro-voice label; closing notes share one
      rule. Honest states: disabled controls are legible (4.7–5.3:1, were 2.2–2.7:1); "Run
      forecast" stays enabled with aria-busy; an empty start date is a field error with
      focus on the field and the other fields level, instead of a "Signal lost" alert; a
      changed window marks the forecast out of date instead of blanking it; a failed search
      has Retry; light-curve results are a verdict family instead of the disposition badges
      and the conflict triangle; the forecaster's caveat is a quiet note. Copy and
      structure: the Target page is a chapter with the candidate name as its h2; "1 id",
      "1 attribute disagrees"; "Search stars and candidates"; four waiting tiles on a cold
      start; "Period (d)", "SNR ≥ 7", "P ≥ 30 d" in the API, fixture and page; "host Teff",
      "Who says what", "About & methodology"; the landing description says what the page
      shows in the route table, the static shell and the served head, held together by a test.
- [x] N. Code review of the design diff (six readers per repo — state logic, markup and a11y,
      CSS cascade, copy and docs, tests and gates, API and shell — each measured in the
      browser; 26 findings for this repo, four confirmed by an adversarial refuter, the rest
      hand-triaged, 23 fixed). Phones: the colophon's touch tap boxes lay over the next line's
      links, so a tap on "ExoFOP-TESS" could open the issues page (the box pushes the lines
      apart now, and the dotted rule reads at 5.5:1, was 1.5:1); hiding the clock left the "?"
      tour button floating beside the brand, 179 px short of the edge (the brand takes the
      row); the forecaster's Run button dropped 22 px under the pointer when the start-date
      message grew the line (pinned under the label line beside the fields); the 16 px control
      floor was keyed on width, so a phone in landscape still zoomed (device trait now); the
      forecaster's submit stayed 36 px on touch; a pinned name link could not be truncated by
      the cell's ellipsis on a 320 px phone (it truncates itself). Keyboard: a list reloading
      in place was inert for the mouse only, so Enter on the pager kept paging through the
      request (the kept wrapper swallows clicks while it loads); a failed page turn dropped the
      focus to the body (Retry takes it); a tab or view link focused by keyboard stayed clipped
      under its strip's fade (revealed on focus, with scroll-margin clear of the fade); the
      pager's range is a status region so a page landing is heard; the search bar rang for any
      descendant; a control scrolled under a pinned column stayed hidden on focus. Lists: while
      a kept page reloaded the pager printed a range true of neither the rows on screen nor the
      page in flight (it names the page in flight); Next stayed live on a page past the end;
      one past-the-end predicate for the pager and both views, with a test. API and copy: GET /
      was the one shell served verbatim from web/dist, with its build-time head and no cache
      header, because Starlette normalises the root to "." before the fallback sees it (it
      renders like every route now, and the served-shell test holds it to the table); "Orbital
      period · days" under a KV strip that says "Period (d)"; the README and the MCP README
      still said "host-Teff" and "host-temperature"; "1 ids · by source". Tests: the
      forecaster's settings-change updater is a pure function with a test; the inert pager ends
      and the past-the-end predicate are tested; test_root binds to the route table instead of
      a copy literal; the fast CI job names its skips. Left: the fixture mock's total is the
      fixture's (so Next in fixture mode lands on "nothing on this page"); a hook test would
      need a DOM environment; a tab's focus ring under the fade is pre-existing where the strip
      fits.
- [x] O. The 404 page opens with the chapter head like every other view (it was an empty state
      with no h1, the one route whose heading outline differed): "Page not found" as the h1,
      the path in the description, the two ways back beneath.

# Domain-ready SEO, 2026-12-12 (branch claude/domain-ready-seo; the apex domain is not bought yet)

- [x] A. One origin: `site.origin` in web/public/seo-routes.json; `scripts/set_origin.py
      https://new.domain` (with `--dry-run`) moves every copy and records the old one under
      `site.former_origins`; tests/test_origin.py holds index.html, the README and the script
      to the table. The satellite link reads ORBITAL_ORIGIN (default today's orbital host).
- [x] B. Target pages carry the planet's own head: title, description from per-source claims,
      one canonical per planet (canonical name when it resolves back, else the numeric id),
      JSON-LD; an unknown id is a 404 with noindex. Cached per identifier.
- [x] C. /robots.txt and /sitemap.xml (index over /sitemap-N.xml past 45,000 URLs) served by
      the app: sections, named confirmed planets, planets and hosts with a recorded conflict.
- [ ] D. On the switch day: run set_origin.py, rebuild web, restart; the Caddyfile (orbital
      repo deploy/) proxies the new host and 301s exo.vibcreates.com to it, path kept; submit
      the new sitemap in Search Console (a new property; the verification meta is per account).
- [x] E. The canonical-name check and the resolver match lower(name) without an index (a scan
      of candidate and entity_identifier per uncached head); expression indexes on
      lower(canonical_name) / lower(id_value) would make both index lookups. Measure on the
      real graph first.
- [x] F. og:image is still the site-wide card on target pages; a per-planet card would need an
      image renderer. (Done 2026-12-22: api/share_card.py draws one with Pillow.)

# Domain-ready SEO, review fixes, 2026-12-12 (same branch)

- [x] G. B's numeric fallback was not stable: the rebuild renumbers candidates. A planet whose
      name another planet answers to first is now addressed by its own TOI, KOI or CTOI (when
      that resolves back to it); with none, its page canonicalises to itself and the sitemap
      leaves it out. A DB test renumbers the graph and checks no canonical moves.
- [x] H. A rebuild is noticed (api/graph_stamp.py, a primary-key read once a minute): cached
      heads are dropped and the sitemap recomputes in the background. A miss is cached 5 min.
- [x] I. Head lookups and the sitemap refresh use bounded connections (connect, lock and
      statement timeouts) and the head lookups their own 8 threads, so the rebuild's lock or
      a dead database host cannot stall the site. The sitemap is warmed at start-up; its
      sections-only outage fallback is sent no-store.
- [x] J. A backslash in a planet or facility name no longer 500s the page (function
      replacements in render_head); a trailing-slash URL keeps the server's head.
- [ ] K. Which twin owns a shared name is still the lowest candidate_id (the resolver's own
      rule, shared with /api/target); a rebuild can hand the name to the other twin. Both
      canonicals stay self-consistent; a stable tie-break belongs in the resolver.
- [x] L. Measure the sitemap's cold compute and the head query on the real graph (E still
      applies: the owner lookups match lower() without an index).

# Testing gaps closed, 2026-12-16
- [x] useApi has its own tests (jsdom, five cases: plain clear, kept page, new keepKey, failed run
      and Retry, stale answer). Writing them found a latent trap: with a loader function that
      keeps its identity across renders the hook never refetched, because useCallback(loader,
      deps) handed the same function back; the loader is wrapped now.
- [x] The offline fixture mode's pagers count the rows the mock can serve, not the real
      corpus's total, so Next no longer lands on "Nothing on this page".
- [x] CI's web job runs the Python tests that serve the built shell (they skipped in every
      Python job, which has no build); REQUIRE_WEB_DIST turns a missing build into a failure.

# The Roman Space Telescope, 2026-12-22 (spec: docs/specs/roman.md)

- [x] The graph can hold what Roman will find: discovery method, year and facility, planet mass,
      orbit size, stellar mass and distance (migration 0008), and the values of hosts that have no
      TIC number.
- [x] A claim says what kind of number it is (measured, calculated by the Archive, minimum mass,
      upper or lower limit). Only measurements count as disagreements or as "the smallest planet".
- [x] The nightly reads MAST's public list of Roman exposures and the detector outlines near
      catalogued stars, and marks the stars inside them. On the day it was built: 7,753 of 17,512
      stars, 1,929 of them hosts of confirmed planets, in 15,096 exposures.
- [x] /roman, a panel on planet pages, four API routes and three agent tools.
- [x] The image migrates the database before it serves, so a plain rebuild is the whole deploy.
- [ ] After the first nightly with this version: the footprint backfill takes about 8 minutes once.
      Check that `roman_footprints` ended ok in the ledger and that /roman has numbers.
- [ ] When the Archive credits its first planet to Roman, check the facility name against the
      pattern in api/roman.py.
- [ ] When the mission publishes a list of candidates, write its loader and its place in
      identity/precedence.yml.
- [ ] MILESTONES in api/roman.py is read by hand: after 2027-01-01 confirm that science operations
      began, and re-read the season dates each quarter.

## Two reviews of it, 2026-12-22

- [x] The data, the nightly and the deploy. An empty, broken or cut-off answer from MAST is an error
      and erases nothing. A star is placed by the calibrated image's outline: MAST lists the raw file
      under the same name, with an outline up to 9 arcsec away, and 5 stars were listed that are in
      no calibrated image. A failed Roman step costs neither the graph nor the last coverage. The
      ingest names the sources that failed and exits 1, and ends itself after an hour. A migration
      that failed is tried again every five minutes.
- [x] The pages. Links and file lists go by name, not by the number that every rebuild gives to
      another planet; stars with twin records count once; all 23 programs are named; the map works
      with a keyboard; the mission's dates were checked against their sources.
- [x] Rehearsed as production will do it, from empty Roman tables: 15,448 exposures in 57 s, 2,313
      outlines in 463 s (two errors of MAST's own on the way, each cured by the second attempt),
      then the rebuild.
- [ ] After the first deploy: `docker compose logs exo-api | grep '!!'` prints nothing.
- [ ] Should a value outside a published limit count as a disagreement? TOI-2796 b has 15.08 Earth
      radii in the TESS list against "more than 17.26" in its paper, TOI-3807 b 10.09 against "more
      than 18.49". (Twelve planets opened with the value that the limit in NASA's composite table
      rules out, Kepler-323 b with 684 Earth masses; they open with the limit now.)
- [ ] Should `/api/health` name a missing migration? It never looks at the database today.

# A share card per planet, 2026-12-22 (docs/specs/share-cards.md)

- [x] /og/target/{ident}.png draws a planet's name, status, numbers, disagreements and size beside
      Earth from the facts its page head uses; og:image and twitter:image name it, with alt text.
- [x] web/public/og.png is drawn by the same code and carries no number. The screenshot it replaces
      showed November's counts. A test fails when it was drawn for another design or address.
- [x] Laid out every card of the real graph once: no text leaves a card or covers another.
- [x] /og/roman.png is the Roman page's card: its numbers and the map of the stars it has imaged.
- [ ] After the deploy, paste a planet link into one chat app and one social network and look.

# What counts as a disagreement, and a site that answers through the rebuild, 2026-12-22

Two rounds of reviewers read main at d43b805 and confirmed each other's findings; the repairs were
made in groups and reviewed again. The findings are named by their numbers in the commit bodies.

## The graph
- [x] One rule for what counts (identity/disagree.py), in words on /about and in README. The landing
      page said the catalogs disagree about 3,437 planets; for 85 percent of them no two sources did.
      A label NASA puts on one set of values, a Kepler table it has replaced, the 5,780 K the TESS
      lists give an unmeasured star, and a radius larger than the Sun's are shown and do not count.
- [x] Each planet has one page: 64 were stored twice (TOI-2010 b beside "TOI 2010.01"), and
      Kepler-444 was two stars. NASA's own filing joins them, then the period.
- [x] The 59 planets NASA marks as questioned are CONTROVERSIAL; six Kepler labels that had no word
      are mapped (migration 0009).
- [ ] After the first rebuild in production, open three planets of each conflict list. Expect about
      470 rows for the verdict instead of 3,437.

## The nightly
- [x] Pages answer while the graph is rebuilt (they hung for up to 48 s, and a rebuild could
      deadlock with the API's own threads), and while the database restarts.
- [x] An error page, an empty table, a cut-off file or a pull with less than 90 percent of the last
      good one's rows is refused, the last good data stay, and the owner hears of it.
      EXO_ACCEPT_SHRINK=<endpoint> accepts a real shrink once.
- [x] New planets carry the day NASA released them; the footer says how old the oldest data are.
- [x] A page read before a rebuild is not kept after it.
- [ ] The six graph tables level off at about twice their size (250 to 300 MB more), once.
- [ ] Skipping the rebuild on nights without new data needs a record of what built the graph.
- [ ] After a database outage, /planets showed its error once more after Retry.

## Follow-up and light curves
- [x] The forecast finds every crossing. It looked every 30 s, and a low satellite moves over 20
      degrees in that time, so half of the crossings within 5 degrees were missing. Checked against
      brute force on 16,100 synthetic satellites: none missed, none invented.
- [x] It knows day, night and the Earth's shadow, starts on a good night and offers the next one.
- [x] Target positions are carried from J2000 to the date in the API and on the page; they were up to
      0.38 degrees off against the satellites.
- [x] A missed planet's light-curve note says what the search found instead.
- [ ] A satellite is called sunlit by its closest approach only (about 6 percent of passes at 5
      degrees change on the way), and the next dark window can be months ahead without a word.
- [ ] Regenerate recovery_report.md in production, where the 58-target run lives, and run one
      forecast on real element sets.

## Pages
- [x] Links open at the top, Back returns to the place, lists keep their page and search in the
      address, the tour closes when a page opens. Checked in Chromium only.
- [x] /planets shows every disagreement beside the name; every page prints as ink on paper.
- [x] Checked against outside sources: Roman's frames of September 14 were unfocused tests and its
      first public images came on December 7; the Archive credits a place with a discovery, so the
      page no longer says that an observatory "discovered" the planet.

# The planet's page, 2026-12-22

- [x] A range made by several papers was credited to one of them. A cell cites a paper only when
      nothing else stands behind it; else it says how many references there are and whose the ends
      are, and opens every claim, linked to its paper (source_url in /api/target).
- [x] "Sources agree" stood beside planets that only one source knows. The page, the served text and
      the share card now name the one source, or say that no disagreement is recorded.
- [x] On a phone each attribute stands above its claims. The values used to lie past the edge.
- [x] Three or more numbers that differ are drawn on one axis, a dot a claim, because a range does
      not say whether one value is off or all of them differ. "Download CSV" gives every claim.
- [x] The page says when a number is TESS's default, when TESS lists a multiple of the period, when
      the same signal stands under another star, when NASA's planet tables do not list the planet,
      and why a microlensing paper gives several values. It links to NASA's and ExoFOP's own pages.
- [x] One paper does not disagree with itself (identity/disagree.py): 7 of 378 periods were pairs of
      solutions that one paper gives.
- [x] The front page stands when no TOI was alerted in any month shown, and its first chart fits on
      paper.
- [ ] After the deploy, open one ExoFOP link from a planet's page: that host is blocked where this
      was built.

# The conflict lists can be searched and taken away, 2026-12-22

- [x] /planets shows what the sources disagree on and the archives beside the planet's name, in view
      from 768 to 1920 px. The subject of the page was the last of nine columns. A table's first
      column stays put while the rest scrolls, on every screen.
- [x] /conflicts finds a planet or a host in a list by any name the search knows, can keep only the
      false positives that another catalog confirms, and gives the rows it shows as CSV. Before, a
      list of 3,000 rows could only be paged through. The filters are in the address; a line says how
      many rows of how many, as of which day and from whom. The agent tool takes the same filters.
- [x] A fourth list: orbital periods more than 1 percent apart, 371 on a graph without ExoFOP's own
      tables. Of the first 80 rows, 31 are whole multiples of a shorter period and say so ("58
      times"), 33 are orbits of 700 days or more that later papers measured again, 16 are others. A
      period of 0 means unknown and never counts.
- [x] Lists, counts, filters, file, agent tool and report read the one rule in identity/disagree.py.
- [ ] After the first rebuild in production, look at the first page of the period list with ExoFOP's
      rows in it.
- [ ] Open a downloaded file once in Excel, Numbers and LibreOffice; it was checked as text only.

# Finding a planet and linking to it, 2026-12-22

- [x] A planet is found however its name or number is written (api/spellings.py, one list of rules
      for search, addresses and the agent tools). Before, "Kepler-452b", "TOI-700.02" and "51 Pegasi
      b" were "Page not found". What was typed is tried unchanged first, so all 79,859 stored names
      open the planet they opened before; none of 68,295 other spellings opens a wrong one.
- [x] Links last. The nightly rebuild numbers the candidates again, so every row now carries
      preferred_id, and web/src/lib/planetLink.ts builds every link from it. A test fails when a view
      writes one by hand. A dossier opened under a number or an alias takes the planet's own address.
      Old numbers still answer.
- [x] The agent tools take an id as a number or as text and say which one to keep.
- [x] Search lists each planet once, counts planets, and its examples are disagreements that count,
      checked against the built graph by a test.
- [x] E and L above, measured on a copy of the real graph (old code, then new): an address 22 ms,
      2 ms; a page head 68 ms, 13 ms; the sitemap from cold 10 to 14 s, 3 s; the broadest search
      0.74 s, 0.15 s. Migration 0012 keeps every name without case, blanks and hyphens in an indexed
      generated column. An index on lower() alone would not have found "Kepler-452b".
- [x] Connections that only read switch off Postgres's query compiler (SET LOCAL jit = off): it took
      1.2 s over a lookup that runs in 0.03 s, and a connection lives for one request.
- [ ] K above stays open: the lowest candidate_id still owns a name that two records share.
- [ ] After the deploy, open a few saved numeric addresses and one spelling such as
      /target/Kepler-452b in production.

# The merge and the first night, rehearsed, 2026-12-22

- [x] The whole deploy on a copy of the evening before it: the image's start command, the pages on the
      migrated graph, the first night, a second one, one with the Archive's rows in another order
      (the same graph, to the last id), one without a network, a rebuild killed half way, a deploy
      while the old release held the tables, the old release put back on the new database, and an
      open tab of each version on the other's API. No page failed but those the README names.
- [x] Four things came out of it and are repaired. The list of temperatures took 14 s until the first
      rebuild. A filtered list ran into its time limit while that rebuild was running. The evening
      refresh took the morning's pull for fresh, though it lacked the columns this version asks for,
      so /roman would have counted no microlensing planet until the next morning. And every deploy
      met an open tab with "Catalog fault" on the first page it had not shown before.
- [ ] After the first nightly, /roman counts about 296 planets found by microlensing. If it says 0,
      the pull of NASA's composite table failed: run `scripts/ingest_all.py` and
      `scripts/build_graph.py` again in the container.
- [x] Is a community member's "candidate" a second opinion about a planet? Of the 473 verdict rows
      that the live data of 2026-12-22 give, 274 rest on ExoFOP's community list alone: 201 are
      planets for everybody else (HAT-P-25 b, Kepler-12 b, HD 110067 b), and 72 the TESS working
      group has ruled out or calls ambiguous. No: 298 of that list's 299 entries among the live
      site's rows say "candidate", which is the report itself. It stays on the page and does not
      count once any list says more (`community_report` in `identity/disagree.py`), which leaves 199
      rows, and 197 once two KOIs no longer share a planet. Before the deploy the site says 3,437,
      so the number falls once.

# What a first-time visitor found on the merged version, 2026-12-22

- [x] Every page was opened at 390, 768, 1024 and 1440 px by somebody who had never seen the site.
      Twenty commits came of it: values that NASA's own limit rules out no longer open a page, a
      star's planets come before its false positives in the search, the source codes are explained,
      the follow-up page opens with the forecast, an unknown planet gets a way on, and the tour
      points at what it tells about.
- [x] Compared with NASA's own tables of that day: all 6,488 planets open under their name and lead
      with its composite value for period, orbit, temperature, star and distance. Mass, radius and
      log g differ only where NASA gives a limit and a measured value fits it.
- [ ] After the first nightly in production, open Kepler-323 b: it should say "< 3.9" Earth masses.
      The corrected values, the joined twins and the new counts come with that rebuild, not with the
      deploy.
- [ ] TESS names are written "TOI-4462.01" in two places and "TOI 7858.01" in titles, pages and
      addresses. The literature has the hyphen; names, shared links and the sitemap would change.
- [x] "WD 1856 b", "PSR B1257 12 b" and "BD 20 2457" were found only with their plus sign. A blank
      between two numbers, or after BD, is now also read as one (api/spellings.py). Migration 0012's
      columns stay as they are: they keep the sign, which tells BD+08 from BD-08.
- [x] On a phone the caveats stood before the forecast form as a screen of text. Each now folds out from
      its point, and the form begins 580 px higher. A conflict list still begins 780 px down.
- [x] On a slow phone line (1.6 Mbit/s) the page stays black for about 1.8 s, although its text has
      been served: it is hidden on purpose until the script runs.

# After the follow-up, 2026-12-22

- [x] A planet's page draws its numbers paper by paper, by the year each paper came out
      (`web/src/components/PaperYears.tsx`): 3,392 of the 6,488 planets have at least one value with
      papers of three different years. The period of 55 Cnc e shows best what it is for.
- [x] A forecast on /followup writes its settings into the address, so it can be kept and sent. Whoever
      opens it gets the same question, asked of the newest element sets.
- [x] The names of the IAU's three campaigns: `identity/proper_names.json`, read from NASA by
      `scripts/collect_proper_names.py`. They find their planets, stand on their pages and in a list
      on /planets, and join nothing. They appear with the first rebuild after the deploy.
- [x] Icons for phones, bookmarks and link previews, and a manifest.
- [x] Pages keep their place while they load: the shift on a slow phone line was 0.304 on a planet's
      page and is 0.000.
- [x] Three independent reviews of these, for the server, for the web and as a first-time visitor.
      They came to 16 findings, four of them made by two reviewers, and all are repaired: Back to a
      forecast's address showed another planet's forecast, "pro" filtered a list down to every named
      planet, "KOI" opened XO-4 b, whose star is Koit, a dot stood at another paper's year, and a
      night that was over was called the next one.
- [ ] Run `scripts/collect_proper_names.py` again when the IAU has named more worlds.
- [x] The values are kept without their uncertainties, so no picture can show error bars. NASA's tables
      give them (`…err1`, `…err2`); `source_assertion` would need two more columns. (See the section
      after this one.)
- [ ] A page or feed of what each night changed: new planets, verdicts that turned, disagreements that
      came and went. The graph is rebuilt every night and keeps no yesterday to compare with.

# Error bars, 2026-12-22

- [x] Every claim keeps how far off its source says it can be (migration 0013, `err_plus` and
      `err_minus`), from NASA's tables and from ExoFOP. The pages show it beside the value, at the
      resolved value, as a line through the dot in both charts, in the claims CSV and in the API.
- [x] A disagreement about a number says how many sigma the two values are apart that the margins
      explain least (`tension` in `identity/disagree.py`, the same rule in SQL and in Python, checked
      against each other on every planet). It changes nothing about what counts as a disagreement.
      `min_sigma` on `/api/conflicts`, its CSV and the MCP tool, and a switch above the three lists.
- [x] With NASA's tables of 2026-12-22, and without ExoFOP's: 445 of 2,996 radius gaps are 3 sigma or
      more, 159 of 371 period gaps and 120 of 768 temperature gaps. 268, 21 and 47 have no two values
      with margins that are too far apart.
- [x] Two reviews, one of the numbers and one as a first-time visitor. The numbers held: no difference
      in any margin, and the same sigma for 8,523 conflicts by a second program. Repaired since:
      a note no longer turns one side of a margin into a "±" ("0.89 ± 69" for +69 −0.15), so
      `tension` gives both sides of both; a list names the two values its sigma is about where they are
      not the ends of the range (1,200 rows of 3,799); "10,170 ± 0.63" shows no margin finer than the
      number; lines of one year no longer fall on each other in Paper by paper (1,998 to 16); and the
      charts leave room for the usual line, so half as many run out of the picture (41,043 to 20,919
      of 176,562), with an arrow at each end that still does.
- [ ] The margins arrive with the first nightly after the deploy, which asks NASA for its tables again
      because the last pull lacks the new columns. Until then the column says a dash and the switch
      leaves an empty list.
- [ ] ExoFOP was not reachable while this was written, so the names of its error columns come from its
      export as it was known before ("... err" and "... Error" are both read). After that nightly look
      at a TESS candidate that only ExoFOP lists: its radius should have a margin.

# New papers, 2026-12-22

- [x] What new papers changed, on a page of its own (`/papers`, `GET /api/papers`, MCP `new_papers`)
  and in short on the landing page. The site showed the newest value of a planet, and not that it was
  news: the mass of K2-105 b went from 15.4 to 5.0 Earth masses in November and no page said so. In the
  three months to 2026-12-17 new papers moved 70 numbers of 48 planets by 1% or more, five of them
  further than the margins explain (the period of pi Men d by 12 sigma), and brought 11 first masses and
  124 planets. The rule, at the head of `api/papers.py`: a paper is news on the first day on which the
  archive had it for that planet, and its numbers are set beside those of the latest-published earlier
  paper of the same kind. A paper older than that one is no news, and a minimum mass is only set beside
  a minimum mass.
- [x] A planet's own page has its part of the list, above what every source says (`new_papers` in
  `GET /api/target`, out of the memory of `/api/papers`, so no page waits for it).
- [x] On a phone such a table stands in blocks, each cell under its name (`DataTable`, `phoneBlocks`): in
  a line that scrolls sideways the new number was past the edge, and of the new planets only a column of
  dashes was in sight.
- The days of release come with the first pull that asks for them (`releasedate`, asked since
  2026-12-22). Until then the page says so and the landing page leaves the panel out.
- [x] Two reviews again. The numbers one rebuilt the three lists with a program of its own and found no
  difference, and then where the rule itself misleads: NASA dates an entry anew when it corrects it, so
  HD 114082 b of 2022 would have been a new planet (the kept copies of `raw_ps` now know better, and
  such a row says "by Nov 1"); the first real mass of a planet whose minimum mass was known was in no
  list (HD 65216 b and c); a paper on a microlensing planet gives several solutions and the page named
  one (it now says "one of 4 solutions, 66.74 to 988.4"); a second paper of the same day vanished; and
  "new papers" were sometimes five years old (the row now has the month). The visitor could not find
  the five steps that the headline counts (a box and the sentence itself now lead to them), stood at the
  foot of the next page after "Next" on a phone (`Pager` now shows the first row, here and on the
  conflict lists, and Back still returns to the old place), and found the new planets' table cut at
  1,024 px (margins and names of papers now wrap).
- [x] Two fresh readers checked those repairs. The three lists, the part of each of the 172 planets, and
  the pages at six sizes held. Repaired since: NASA replaces the reference of an entry when its preprint
  comes out in a journal, and one that it dated anew at the same time was news again, as if no copy had
  it (it now takes over the days of the entry whose place it took, by authors and year); when the paper
  that confirmed a known planet was gone, the numbers of the next one were in no list (they are first
  numbers); "Largest change in percent first" did not go by percent; and from January on the landing
  page would have said "since July 15" of a day in the year before.
- [x] Firefox 162 and WebKitGTK 2.52, which is Safari's engine, for the first time: all pages at 1,280 and
  390 px show the same text as Chromium, without a script error or a sideways scroll, and searching,
  filters, paging, Back, the tour, the fold-outs and a forecast work. A real phone is still to be tried.
- [x] A phone's keyboard lay over the results of a search, and its "Search" key did nothing: it puts the
  keyboard away now, on both search fields. The conflict lists begin 140 to 155 px higher on a phone: the
  introduction is two plain sentences, and the text over each list folds behind its first one.
- [x] A second review by another session, of what the pages say. All sixteen points were checked against the code
  and NASA's tables. A bug: the month of a preprint becomes that of the journal, and when that was later
  than the month of the paper set beside it, a step that had been listed was gone without a word
  (papers now go by the first month known for them). Wrong words: "another list has since said more" of
  planets known before TESS; the 5,780 K "of a star nobody measured", though papers have a temperature
  for TRAPPIST-1; "a number that no paper gave before", though a paper can repeat one that the archive
  left out (the mass of HIP 67522 b); and σ as "how many margins apart", though with two equal margins
  3σ is a gap of 4.2. New words: a forecast more than a week ahead says that it cannot name the
  satellites; twilight is told apart from day; the ± is explained wherever one stands; and About says
  how often 3σ comes up by chance when many papers are compared (2 in 100 with five, 8 in 100 with ten).

# A feed of the new papers, 2026-12-23

- [x] `/papers.xml`, for whoever wants to hear of new papers without coming by: an Atom feed with one
  entry per day of release, so about one a week, that says which numbers changed, which are the first of
  their kind and which planets are new, with the numbers, margins and papers of the page
  (`api/papers_feed.py`, written from the answer of `/api/papers`). Every page names it in its head, and
  the page of the new papers links to it. An entry's id is a tag URI of its day, so a move of the site
  does not tell everything again. Two feed parsers (feedparser, atoma) read it without a complaint, and
  the 412 numbers of the example data look as they do on the page.
- Until the first pull that asks for the days of release it is a feed without an entry.
- [x] Two readers who tried to break it found that one odd row was enough: a planet without a lasting
  address (a slash in its name), a paper whose month NASA gives as 00, or a character that XML does not
  have made the feed fail for up to 90 days. The planet now stands there without a link, the paper with
  its year alone (the page would have said "undefined 2008"), and the character is left out. An entry's
  `updated` moves on when NASA gives a paper in it a new date. 15 faults put into this, one at a time, are all
  noticed by the tests, and the answer for the real catalog is the one of before.
- A paper that NASA corrects in the month it came out in gets the day of the correction some days later,
  on the page and in the feed, because the copies with its first day are pruned. Keeping the days in a
  table of their own would end that. Left open: it is one line in the feed a second time.

# Pages that show what they are about at once, 2026-12-24

- [x] The build draws every page as the app shows it before any answer is there
      (`web/src/firstPaint.tsx`, run by `web/vite.config.ts`). The server sends that along, with the
      name of the planet in it (`api/first_paint.py`), and the page asks for its data and its
      scripts at once. On 1.6 Mbit/s with 150 ms and half a processor a planet's name stands after
      0.55 s instead of 1.6 s, and its first figure after 1.4 s instead of 1.6 s.
- [x] What a visitor does before the app has started is kept: typed text, a tick, what was folded
      out, the keyboard's place, how far the page is scrolled, a strip that was moved, the last
      button that was pressed. The app waits for a press that is under way, and for a pause while a
      number is being typed (`web/src/lib/takeOver.ts`).
- [x] The server shows no more than it is sure of: with a query in the address only the head of the
      page, for a planet that is not there only the frame. An address that only the server would
      know (`//planets`, `/index.html`) is sent to the page it means.
- [x] When the app's script does not come, because a deploy has replaced it or the line broke, the
      page loads itself anew, once a minute at most, and else shows its text and says so.
- [x] The drawing and the started app are the same to the pixel on every page, in Chromium, Firefox
      and WebKit (Safari's engine), on a computer and at phone width. A planet's name moved down by
      57 px when its data came, in windows of 481 to 639 px: it stays.
- [x] The heading font weighs 59 kB instead of 121 (`web/src/fonts`). A page's script is fetched
      when its link or its row is pointed at, so nothing says "Loading view" on the first click. The
      keyboard has a link that skips the frame.
- [x] Four looked for faults in the server's part, in the change from the drawing to the app, in the
      font and as a visitor on a slow phone, and four more tried to refute what those had found.
      Real, and repaired:
  - Back from another site took the filter off a conflict list and changed its address, because the
    browser puts back what stood in a field.
  - A reload or Back jumped away from somebody who had begun to scroll or to type before the app was
    there. One element that a translator adds to the page lost the text, and "Planet radius" opened
    "Period".
  - Firefox and Safari stop whatever a page is still fetching as soon as its reader sets out for
    another one. The page took that for a loss: it loaded itself anew and so called them back, or
    its last word was "Signal lost". Now nothing is said and nothing is loaded anew, and if they are
    still here after ten seconds, or come back, it is fetched again (`web/src/lib/leaving.ts`). An
    iPhone does not tell a page that it is being left, so there the words may still flash.
  - A page that was still loading ended after one screen, so nobody could scroll ahead. What is
    still loading takes two screens now, and what follows it waits. In 160 tries, with the answers
    one after the other in both orders, what a reader looked at stayed where it was.
  - The second click of a double click counts only on what the first one was on
    (`web/src/lib/secondClick.ts`): a page that has changed in between is not clicked by accident.
  - On a phone a shared link, a reload or Back opened a tab that stood past the edge, on the light
    curves and on Roman's stars: nothing said which list was open.
  - After an answer that was no data, Retry showed the old one once more.
  - The light-curve page jumped by 185 px when its answer came. Its tiles stand from the start.
  - "Skip to the content" was printed on every sheet, over the text. The small charts of a planet
    were too wide for the paper.
  - Under a contrast theme of Windows the selected page and the colored dots of the claims could not
    be told from the rest. Letters such as š and ě were drawn in another font.
- [x] 132 faults were put into this part one at a time. A test noticed 124 of them at once and seven
      more once their gaps were closed; the last one changes nothing that a visitor could notice.
      For what follows below it was 169 more, and a test notices each.
- [x] Then axe-core over every page, a browser that translates them, three more who looked for
      faults with three who tried to refute them, and the same twice more for what had changed by
      then. Real, and repaired:
  - A page that Chrome translates for its reader broke at its next change: the translator takes away
    the texts that React goes by. The page keeps the two together now (`web/src/lib/translated.ts`).
    Random walks with Chrome's own script, its questions answered here and not sent out, ended
    without a crash and on the same page as without it. Firefox's own was tried too, Safari's only
    as a model.
  - Safari gives a page back as its reader left it, and one that they had left before the app was
    there stayed a drawing for good. It is loaded anew. When the script of one view is lost, the
    frame of the app stays with its links. Chromium drops a script without a word when its reader
    sets out for another page, so whoever stays after all gets one after ten seconds.
  - The home page said "In the same span" of TESS's candidates, although the sentence before had
    named another day.
  - Enter closed the guided tour, because the closing button had the keyboard at every step. It goes
    on now.
  - The next page of a list begins at its first row also when that is half under the bar at the top,
    and whatever the keyboard reaches stands clear of the bar. The light-curve page has no empty
    tabs.
  - On a phone the tiles with figures stand two in a row. Links in running text are underlined:
    color alone told them from the words around them. Safari's Tab key reaches what scrolls by
    itself.
  - In Firefox with one's own light colors 16 buttons and fields on seven pages were white on white.
    On paper panels lay over each other in Firefox and Safari, and Firefox kept the charts as narrow
    as the paper.
  - "Show the largest movements" closes the list of the verdicts and stays where it is. The reader
    had been left 700 px further down, in another panel.
  - While the next answer was on its way, a conflict list said of the new word that nothing matched
    it, and gave the old number under a new filter. It speaks of what was asked. The search keeps
    its hits while somebody types, and says to a screen reader how many there are.
  - "+169 net since Jul 15" would have read as five weeks in August 2027 and meant thirteen months.
    A short date names its year when that is another one.
  - Some links were still told apart by their color alone. A test opens every page and looks for
    more (`web/src/__tests__/links.test.tsx`).
  - In a window of 320 px the name of a value lay over the resolved one. A paper's link and the line
    below it that opens a list stood too close for a finger.
  - The hits of a search stood in a box that scrolled by itself: Back began at the first one, and
    only the first ones were printed. They are a part of the page now. Back from a planet finds the
    home page's list of movements as it was left.
  - "This page did not load completely" came ten seconds after a reader had set out for another page
    and stayed, although the app was there by then. It comes only when the app has not begun.
  - An extension that cuts a text of a translated page and marks a part of it in one go took the
    words away at the next change: 1,269 of 3,500 random runs ended wrong, and now none of 7,000.
  - A long word in a search or an address made the page wider than a phone.
  - On landscape paper what followed a long list lay over it in Firefox, and in Safari's engine
    `/planets` took seven or thirteen sheets, because that engine sets no columns of text on paper.
    In 184 prints from three browsers' engines nothing lies over anything now, and it takes four or
    five.
  - In the legend of the TESS queue the "17%" of the false positives was hidden under the next words
    in 32 of 159 window widths.
  - Hypothesis, with which scientists mark and discuss pages, is a part of the page, and so is
    Google's translator in a page that Google shows itself. The app took what they do for React's
    work, and the marked words moved to the end of their sentence. It looks at React's own account
    of a node now, which says what React is about to change. With the real client 56 of 56
    paragraphs in both apps stay whole. A mark that is made right after a change stays.
  - That the module does nothing when nobody translates was tried with 9,000 random pages and with
    334 states of the real apps, next to the same ones without it: node for node the same.
  - A script in the page that replaces a word and writes every other text back as it was stopped
    every page for good at its next change: the app took that for React's work, drew the sentence
    anew, and the script began again. What changes nothing counts for nothing now. Translators that
    show only their own words left ours beside them, a tool that empties our texts left them empty,
    and a number could stay old when its sentence had been translated a moment before. A translator
    that is part of the page had its sentence pulled away in the middle of its work when it wrote a
    name that stays as it is: what may be out of date is undone once it is through. Where an
    extension has locked one of the functions that all this needs, the app starts without it.
  - Safari 13 showed the fault panel on every page with a chart, because of one listener that it
    lacks. In a contrast theme the page shone through the bar at the top.
- [x] CI ran two of the files that test the built site. It runs all of them.
- [ ] Not tried on a real phone.
- [x] A last review of web/src/lib/translated.ts found a dozen more cases in which a tool that is
      part of the page was taken for React. One that wrote "…" into a number's box until its words
      were there never came to an end, and a late answer, or the way back to the first words, left
      an old number standing. React writes what its account says once: that is struck off now, and
      who writes it again is somebody else. In 120,000 random runs of tools in the page and beside
      it no wrong word was left, where the version before had 65 in 30,000 of each kind.
- [ ] A tool that shows its own words first and takes ours away a moment later leaves both standing
      or loses its own at the next change, and a badge of an extension that comes empty and is
      filled later goes with a translated sentence's next change.
- [ ] Google's translator has a second way to work, which is switched off today. A page translated
      with it is right, but after "Show original" a sentence that had changed in between lacks words
      until it changes again.
- [ ] Text that somebody is composing with an input method at the very moment of the change stands
      there twice.
- [x] The feed called a number the first where it is the first in NASA's archive: HIP 67522 b's mass
      was measured in 2024, by a paper that the archive does not have. It says so now, as the page
      does.
