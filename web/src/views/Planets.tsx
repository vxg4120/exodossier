import { Link } from "react-router-dom";
import { getFamousPlanets } from "../api/client";
import type { FamousPlanet, FamousPlanetsResponse, NamedPlanet } from "../api/types";
import { useApi } from "../hooks/useApi";
import { attributeLabel } from "../lib/attributes";
import { DASH, fmtNum } from "../lib/format";
import { shortFacility } from "../lib/stories";
import { Panel } from "../components/Panel";
import { DataTable, type Column } from "../components/DataTable";
import { DispositionBadge } from "../components/DispositionBadge";
import { Qualified } from "../components/Qualified";
import { SourceBadge } from "../components/SourceBadge";
import { Async, EmptyState } from "../components/States";

/** The well-known planets (the list lives in api/famous.py), each with what the archives say
    about it and where they disagree. The names the API could not resolve stay out of the page. */
export function Planets() {
  const famous = useApi<FamousPlanetsResponse>(() => getFamousPlanets(), []);

  return (
    <div className="view fadein">
      <header className="vhead">
        <div>
          <h1 className="vhead__title">Famous exoplanets: what each archive says</h1>
          <p className="vhead__desc">
            These are the exoplanets people search for by name. For each one, this page shows what
            each archive with claims about it asserts (the NASA Exoplanet Archive&rsquo;s planet
            tables, NASA&rsquo;s TOI table, ExoFOP or the Kepler KOI table) and names the attributes
            on which the sources disagree. It does not pick a winner; each planet&rsquo;s page shows
            every value with its source.
          </p>
        </div>
      </header>

      <Async state={famous} loadingLabel="Reading the archives" loadingRows={8}>
        {(data) => (
          <div className="stack">
            <Panel title="Planets" meta={countLabel(data.planets.length)} flush>
              <PlanetList planets={data.planets} />
            </Panel>
            {data.named?.length ? <NamedPlanets planets={data.named} /> : null}
          </div>
        )}
      </Async>
    </div>
  );
}

/** The planets that have a name besides their place in a catalog. Exported for its unit test. */
export function NamedPlanets({ planets }: { planets: NamedPlanet[] }) {
  return (
    <Panel title="With a name of their own" meta={countLabel(planets.length)}>
      <p className="hint">
        Most planets go by a catalog&rsquo;s name for their star and a letter. These have a name
        besides, most of them chosen by the public in the campaigns of the International
        Astronomical Union. The names are the ones that NASA&rsquo;s archive lists.
      </p>
      <ul className="named">
        {planets.map((p) => (
          <li key={p.path}>
            <Link to={p.path} className="mono-hi">
              {p.name}
            </Link>
            <span className="hint">
              {p.planet}
              {p.host_name ? `, around ${p.host_name}` : null}
            </span>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

function countLabel(n: number): string {
  return n === 1 ? "1 planet" : `${n} planets`;
}

/** The radius the dossier shows, plus the spread of every radius claim when the claims differ.
    Exported for its unit test. */
export function RadiusCell({ planet }: { planet: FamousPlanet }) {
  const range = planet.radius_range ? rangeText(planet.radius_range) : null;
  return (
    <span>
      <span className="mono-hi">
        <Qualified
          attribute="planet_radius_re"
          value={planet.radius_re}
          qualifier={planet.radius_qualifier}
        />
      </span>
      {range ? (
        <span className="hint planets__range">
          claims span {range[0]} to {range[1]}
        </span>
      ) : null}
    </span>
  );
}

/** Both ends of a range as printed: rounded like the rest of the table, unless rounding would
    print the same number twice, in which case each end as the API sent it (api/famous.range_text
    does the same for the server-rendered page). Exported for its unit test. */
export function rangeText([lo, hi]: [number, number]): [string, string] {
  const a = fmtNum(lo);
  const b = fmtNum(hi);
  return a !== b ? [a, b] : [String(lo), String(hi)];
}

/** Attribute names as one phrase that breaks between them, never inside one ("Host / Teff"). */
function disagreeText(attributes: string[]): string {
  return attributes.map((a) => attributeLabel(a).replace(/ /g, "\u00a0")).join(", ");
}

// What the page is about stands next to the planet's name, and the archives next to that: with the
// disagreements in the last of nine columns the table was 1,900 px wide, and a laptop showed
// everything but them. The host has no column, because it is the planet's own name without the
// letter.
const COLUMNS: Column<FamousPlanet>[] = [
  {
    key: "name",
    header: "Planet",
    render: (p) => (
      <>
        <Link to={p.path} className="mono-hi">
          {p.name}
        </Link>
        {/* the spellings people search for */}
        {p.aliases.length > 0 ? (
          <span className="hint planets__aka">{p.aliases.join(", ")}</span>
        ) : null}
      </>
    ),
  },
  {
    key: "conflicts",
    header: "Sources disagree on",
    render: (p) =>
      p.conflicts.length > 0 ? (
        <span className="disagree">{disagreeText(p.conflicts)}</span>
      ) : (
        <span className="muted">nothing</span>
      ),
  },
  {
    key: "sources",
    header: "Archives",
    render: (p) =>
      p.sources.length > 0 ? (
        <span className="inline planets__archives">
          {p.sources.map((s) => (
            <SourceBadge key={s} source={s} />
          ))}
        </span>
      ) : (
        DASH
      ),
  },
  { key: "disposition", header: "Disposition", render: (p) => <DispositionBadge disposition={p.disposition} /> },
  { key: "radius", header: "Radius (R⊕)", num: true, render: (p) => <RadiusCell planet={p} /> },
  { key: "period", header: "Period (d)", num: true, render: (p) => fmtNum(p.period_days) },
  {
    key: "facility",
    header: "Discovery facility",
    render: (p) =>
      p.disc_facility ? (
        <span className="planets__found" title={p.disc_facility}>
          {shortFacility(p.disc_facility)}
        </span>
      ) : (
        DASH
      ),
  },
];

/** The table, or the empty state when nothing on the list resolved. Exported for its unit test. */
export function PlanetList({ planets }: { planets: FamousPlanet[] }) {
  if (planets.length === 0)
    return (
      <EmptyState
        title="No planets to show"
        message="None of the listed planets resolved in the current catalog load."
      />
    );
  return <DataTable columns={COLUMNS} rows={planets} rowKey={(p) => p.path} stickyFirst />;
}
