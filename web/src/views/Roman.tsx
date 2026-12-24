import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { getRoman, getRomanSky, getRomanTargets } from "../api/client";
import type {
  RomanField,
  RomanKind,
  RomanMilestone,
  RomanProgram,
  RomanSummary,
  RomanTarget,
} from "../api/types";
import { useApi } from "../hooks/useApi";
import { useListParams } from "../hooks/useListParams";
import { useTabStrip } from "../hooks/useTabStrip";
import { DASH, fmtDate, fmtInt } from "../lib/format";
import { planetPath } from "../lib/planetLink";
import { dateSpan, exposureTime, milestoneWhen, overlapSentence, share } from "../lib/roman";
import { fmtDay, plural } from "../lib/stories";
import { DataTable, Pager, pastTheEnd, type Column } from "../components/DataTable";
import { DispositionBadge } from "../components/DispositionBadge";
import { Panel } from "../components/Panel";
import { RomanSky } from "../components/RomanSky";
import { StatTile } from "../components/StatTile";
import { Async, EmptyState } from "../components/States";

const LIMIT = 25;
/** Planets of one star named in its row before the rest fold into a count. */
const PLANETS_SHOWN = 3;
/** Filters named in a star's row before they become a count. */
const FILTERS_SHOWN = 3;
/** Observing programs listed before "show all". */
const PROGRAMS_SHOWN = 5;

const COMMISSIONING = "https://roman-docs.stsci.edu/roman-news-hub/roman-commissioning-datasets";
const BULGE_SURVEY =
  "https://roman-docs.stsci.edu/roman-community-defined-surveys/galactic-bulge-time-domain-survey";

/** What the Roman Space Telescope has to do with this catalog: which of its stars it has imaged
    so far, what happens next, and how the planets it finds will arrive. */
export function Roman() {
  const summary = useApi(() => getRoman(), []);
  return (
    <div className="view fadein">
      <header className="vhead">
        <div>
          <h1 className="vhead__title">Roman Space Telescope</h1>
          <p className="vhead__desc">
            NASA launched the Nancy Grace Roman Space Telescope on August 30, 2026. Its images are
            public as soon as they are processed, so every night ExoDossier checks which of the
            stars in this catalog they contain. The planets it finds will be listed here too.
          </p>
          {summary.data?.checked_at ? (
            <p className="hint">
              The list of Roman images at MAST, NASA&rsquo;s archive for them, was last read on{" "}
              {fmtDay(summary.data.checked_at, true)}.
            </p>
          ) : null}
        </div>
      </header>

      <Async state={summary} loadingLabel="Reading what Roman has imaged" loadingRows={10}>
        {(s) => <RomanPage s={s} />}
      </Async>
    </div>
  );
}

/** Everything under the header. Exported for its unit test. */
export function RomanPage({ s }: { s: RomanSummary }) {
  const c = s.coverage;
  const { total, first_at, last_at } = s.exposures;
  return (
    <>
      {total === 0 || !first_at || !last_at ? (
        <EmptyState
          title="No Roman images on file yet"
          message="The first list arrives with the next nightly refresh."
        />
      ) : (
        <div className="grid grid--stats">
          <StatTile
            lead
            hero
            label="Stars imaged"
            value={c.stars_imaged}
            sub={`${share(c.stars_imaged, c.stars)} of the stars in this catalog`}
          />
          <StatTile
            label="Planet hosts imaged"
            value={c.hosts_imaged}
            sub={`with ${fmtInt(c.planets_imaged)} confirmed planets between them`}
          />
          <StatTile label="Public exposures" value={total} sub={dateSpan(first_at, last_at)} />
          <StatTile
            label="Planets found by Roman"
            value={s.discoveries.length}
            sub={
              s.discoveries.length === 0
                ? "none in the NASA Exoplanet Archive yet"
                : "in the NASA Exoplanet Archive"
            }
          />
        </div>
      )}
      {s.discoveries.length > 0 ? <Discoveries s={s} /> : null}
      {total > 0 ? <SkyPanel s={s} /> : null}

      <div className="grid grid--2">
        <Dates milestones={s.milestones} asOf={s.milestones_as_of} />
        <HowPlanetsArrive s={s} />
      </div>

      {total > 0 ? <ImagedStars /> : null}
      <SmallPrint s={s} />
    </>
  );
}

function Discoveries({ s }: { s: RomanSummary }) {
  return (
    <Panel
      title="Planets Roman has found"
      meta="as the NASA Exoplanet Archive credits them"
      flush
    >
      {s.discoveries.map((d) => (
        <Link key={d.name} to={planetPath(d.name)} className="assert-line">
          <span className="assert-val mono-hi">{d.name}</span>
          <span className="hint">{[d.method, d.year].filter(Boolean).join(", ")}</span>
        </Link>
      ))}
    </Panel>
  );
}

/* ---- the map ----------------------------------------------------------------------------- */
function SkyPanel({ s }: { s: RomanSummary }) {
  const sky = useApi(() => getRomanSky(), []);
  return (
    <Panel title="Where Roman has looked" meta="this catalog's stars, seen on the sky">
      <p className="story__headline">{overlapSentence(s)}</p>
      <Async state={sky} loadingLabel="Drawing the sky" loadingRows={12}>
        {({ fields }) => (
          <>
            <ul className="sky-legend">
              <li>
                <span className="sky-legend__dot is-imaged" aria-hidden="true" />
                in a public Roman exposure
              </li>
              <li>
                <span className="sky-legend__dot" aria-hidden="true" />
                not yet
              </li>
              {fields.some((f) => f.outlines.length > 0) ? (
                <li>
                  <span className="sky-legend__box" aria-hidden="true" />
                  sky its detectors covered (bulge only)
                </li>
              ) : null}
            </ul>
            <div className="grid grid--2">
              {fields.map((f) => (
                <RomanSky key={f.key} field={f} />
              ))}
            </div>
            <p className="hint story__how">{mapNote(fields)}</p>
          </>
        )}
      </Async>
    </Panel>
  );
}

function mapNote(fields: RomanField[]): string {
  const shown = fields.reduce((n, f) => n + f.stars.length, 0);
  return (
    `Two stretches of sky hold most of the overlap; ${fmtInt(shown)} of the catalog's stars are ` +
    "drawn, each at its own position. The blocks in the Kepler field are Kepler's own detectors: " +
    "that telescope stared at this one patch for four years, so its planets line up with them. " +
    "Toward the galactic bulge the catalog is thin, because planets that far away are found almost " +
    "only by microlensing. Roman's own planet survey is aimed there." +
    (fields.some((f) => f.outlines.length > 0)
      ? " The shading there covers the detectors that came near one of these stars, not all the " +
        "sky Roman has seen."
      : "")
  );
}

/* ---- the dates --------------------------------------------------------------------------- */
function Dates({ milestones, asOf }: { milestones: RomanMilestone[]; asOf: string }) {
  return (
    <Panel title="What happens when" meta={`mission dates as of ${fmtDay(asOf, true)}`}>
      <ol className="roman-dates">
        {milestones.map((m) => (
          <li key={m.title} className={m.done ? "is-done" : undefined}>
            <span className="roman-dates__when num">{milestoneWhen(m)}</span>
            <span className="roman-dates__what">
              <a href={m.source} target="_blank" rel="noreferrer noopener">
                {m.title}
              </a>
              {m.done ? null : (
                <span className="qual"> planned{m.overdue ? ", not yet checked here" : ""}</span>
              )}
            </span>
          </li>
        ))}
      </ol>
      <p className="hint story__how">
        Each date links to the mission page it comes from. Planned dates can move.
      </p>
    </Panel>
  );
}

/* ---- how its planets arrive -------------------------------------------------------------- */
function HowPlanetsArrive({ s }: { s: RomanSummary }) {
  const { microlensing, microlensing_imaged } = s.coverage;
  // Counted by the nightly rebuild. Until the first one has read how each planet was found, and
  // which images there are, a zero would say that there is none.
  const imaged =
    s.exposures.total > 0
      ? `, and ${fmtInt(microlensing_imaged)} of them already lie inside a public Roman image`
      : "";
  return (
    <Panel title="How its planets will get here">
      <div className="prose">
        <p>
          Roman&rsquo;s own planet survey is a search for microlensing in crowded star fields near
          the center of the galaxy. When one star passes in front of another, its gravity briefly
          brightens the light behind it, and a planet adds a blip of its own. That finds cold
          planets far from their stars, which other methods rarely can. It weighs a planet against
          its star and shows how far apart the two looked on the sky, but not how large the planet
          is, so a planet found this way usually has a mass, a separation, a host mass and a
          distance here, and a radius only as an estimate.
        </p>
        <p>
          {microlensing > 0
            ? `This catalog holds ${plural(microlensing, "planet", "planets")} found by microlensing so far${imaged}. `
            : null}
          The{" "}
          <a href={BULGE_SURVEY} target="_blank" rel="noreferrer noopener">
            survey
          </a>{" "}
          is also expected to catch more than 100,000 planets as they cross their stars.
        </p>
        <p>
          The night after the NASA Exoplanet Archive lists a planet that Roman found, it appears
          here with its published values and the source of each. A list of candidates from the
          mission itself, like the ones Kepler and TESS published, would be a new source to add.
        </p>
      </div>
    </Panel>
  );
}

/* ---- the list ---------------------------------------------------------------------------- */
const KINDS: { key: RomanKind; label: string; headline: string }[] = [
  {
    key: "planets",
    label: "Planet hosts",
    headline: "Stars with at least one confirmed planet, most often imaged first.",
  },
  {
    key: "microlensing",
    label: "Microlensing",
    headline:
      "Hosts of planets found by microlensing. A new image years after the event can show the " +
      "host and the star behind it moving apart, which helps to weigh the host and its planet.",
  },
  {
    key: "candidates",
    label: "Candidates",
    headline: "Stars with at least one possible planet still listed as a candidate.",
  },
  { key: "all", label: "All", headline: "Every star of this catalog inside a public exposure." },
];

const LIST = { limit: LIMIT, filters: { stars: KINDS.map((k) => k.key) } };

function ImagedStars() {
  const list = useListParams(LIST);
  const kind = KINDS.find((k) => k.key === list.filters.stars) ?? KINDS[0];
  const page = useApi(
    () => getRomanTargets(kind.key, LIMIT, list.offset),
    [kind.key, list.offset],
    { keep: true, keepKey: kind.key },
  );
  const strip = useTabStrip(kind.key);
  return (
    <Panel title="Stars Roman has imaged" meta="most exposures first" flush>
      <div className="tabs" ref={strip}>
        {KINDS.map((k) => (
          <button
            key={k.key}
            type="button"
            className={`tab${k.key === kind.key ? " is-active" : ""}`}
            aria-pressed={k.key === kind.key}
            onClick={() => list.openTab({ stars: k.key })}
          >
            {k.label}
          </button>
        ))}
      </div>
      <p className="conflict-headline">{kind.headline}</p>
      <Async state={page} loadingLabel="Loading the stars" loadingRows={10}>
        {(data) => (
          <>
            {data.rows.length > 0 ? (
              <DataTable columns={STAR_COLUMNS} rows={data.rows} rowKey={(r) => r.host} stickyFirst />
            ) : pastTheEnd(data.rows.length, data.total) ? (
              <EmptyState
                title="Nothing on this page"
                message="The list changed since it was counted. Go back a page."
              />
            ) : (
              <EmptyState title="None yet" message="No star of this kind is in a public exposure." />
            )}
            <Pager
              offset={list.offset}
              limit={LIMIT}
              total={data.total}
              shown={page.loading ? undefined : data.rows.length}
              onOffset={list.setOffset}
            />
          </>
        )}
      </Async>
    </Panel>
  );
}

const STAR_COLUMNS: Column<RomanTarget>[] = [
  {
    key: "host",
    header: "Star",
    render: (r) => (
      <Link to={planetPath(r.candidates[0], r.candidates[0].name)} className="mono-hi">
        {r.host}
      </Link>
    ),
  },
  { key: "n", header: "Exposures", num: true, render: (r) => fmtInt(r.n_exposures) },
  {
    key: "time",
    header: "Exposure time",
    num: true,
    render: (r) => (r.exposure_s === null ? DASH : exposureTime(r.exposure_s)),
  },
  { key: "last", header: "Last imaged", num: true, render: (r) => fmtDate(r.last_at) },
  { key: "filters", header: "Filters", render: (r) => <Filters names={r.filters} /> },
  { key: "planets", header: "Planets and candidates", render: (r) => <Planets row={r} /> },
];

/** The filters by name while they fit, then their number: most of these stars were taken through
    all eight, and the same eight codes on every row say nothing. */
function Filters({ names }: { names: string[] }) {
  if (names.length <= FILTERS_SHOWN) return <>{names.join(", ")}</>;
  return <span title={names.join(", ")}>{names.length} filters</span>;
}

function Planets({ row }: { row: RomanTarget }) {
  const rest = row.candidates.length - PLANETS_SHOWN;
  return (
    <span className="inline">
      {row.candidates.slice(0, PLANETS_SHOWN).map((c) => (
        <span className="inline" key={c.candidate_id}>
          <Link to={planetPath(c, c.name)} className="mono-hi">
            {c.name}
          </Link>
          <DispositionBadge disposition={c.disposition} />
        </span>
      ))}
      {rest > 0 ? <span className="muted">and {rest} more</span> : null}
    </span>
  );
}

/* ---- the small print --------------------------------------------------------------------- */
function SmallPrint({ s }: { s: RomanSummary }) {
  return (
    <Panel title="Where this comes from, and what it does not say">
      <div className="prose">
        <Note lead="Imaged means inside the frame.">
          A star counts when its catalog position lies within the outline of a detector during a
          public, calibrated exposure by Roman&rsquo;s wide-field camera. It may still be saturated,
          blended with a neighbor or lost in a detector&rsquo;s edge. The position is the
          catalog&rsquo;s own, not moved forward for the star&rsquo;s motion since, so a fast star
          at the very edge of a frame can be counted wrongly.
        </Note>
        <Note lead="The early images are tests.">
          They were taken while the telescope was being checked out, and their quality varies. The
          Space Telescope Science Institute has picked{" "}
          <a href={COMMISSIONING} target="_blank" rel="noreferrer noopener">
            sets of them
          </a>{" "}
          for getting to know the data, and does not recommend using the rest.
        </Note>
        <Note lead="The coronagraph is left out.">
          Roman also carries an instrument that blocks a star&rsquo;s light to photograph the planets
          around it. Its files are not counted here, though some of its public test files are of{" "}
          <Link to={planetPath("11 UMi b")}>11 UMi</Link>, a star with a planet in this catalog. That
          planet orbits far too close to its star to be photographed this way.
        </Note>
        {s.spacecraft_url ? (
          <Note lead="The spacecraft itself">
            is numbered in the satellite catalogs like any other.{" "}
            <a href={s.spacecraft_url} target="_blank" rel="noreferrer noopener">
              Its record
            </a>{" "}
            is on the sister site.
          </Note>
        ) : null}
      </div>
      {s.programs.length > 0 ? <Programs programs={s.programs} /> : null}
    </Panel>
  );
}

function Programs({ programs }: { programs: RomanProgram[] }) {
  const [showAll, setShowAll] = useState(false);
  return (
    <>
      <h3 className="story__subhead roman-programs">The programs behind these images</h3>
      <div className="stack">
        <DataTable
          columns={PROGRAM_COLUMNS}
          rows={showAll ? programs : programs.slice(0, PROGRAMS_SHOWN)}
          rowKey={(p) => p.program}
        />
        {programs.length > PROGRAMS_SHOWN ? (
          <button type="button" className="btn story-more" onClick={() => setShowAll((v) => !v)}>
            {showAll ? `Show the first ${PROGRAMS_SHOWN}` : `Show all ${fmtInt(programs.length)} programs`}
          </button>
        ) : null}
      </div>
    </>
  );
}

function Note({ lead, children }: { lead: string; children: ReactNode }) {
  return (
    <p>
      <strong>{lead}</strong> {children}
    </p>
  );
}

const PROGRAM_COLUMNS: Column<RomanProgram>[] = [
  { key: "id", header: "ID", num: true, render: (p) => p.program },
  {
    key: "title",
    header: "Observing program",
    render: (p) => <span className="mono-hi">{p.title ?? DASH}</span>,
  },
  { key: "stars", header: "Stars from this catalog", num: true, render: (p) => fmtInt(p.stars) },
  { key: "exposures", header: "Exposures", num: true, render: (p) => fmtInt(p.exposures) },
  { key: "when", header: "Taken", render: (p) => dateSpan(p.first_at, p.last_at) },
];
