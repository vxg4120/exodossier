import { Link } from "react-router-dom";
import { getFamousPlanets } from "../api/client";
import type { FamousPlanet, FamousPlanetsResponse } from "../api/types";
import { useApi } from "../hooks/useApi";
import { attributeLabel } from "../lib/attributes";
import { DASH, fmtNum } from "../lib/format";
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
          <Panel title="Planets" meta={countLabel(data.planets.length)} flush>
            <PlanetList planets={data.planets} />
          </Panel>
        )}
      </Async>
    </div>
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
          {" "}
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

const COLUMNS: Column<FamousPlanet>[] = [
  {
    key: "name",
    header: "Planet",
    render: (p) => (
      <Link to={p.path} className="mono-hi">
        {p.name}
      </Link>
    ),
  },
  // the spellings people search for sit in a column of their own: the pinned first column is
  // clipped on phones (theme.css), and these are the words a reader came looking for
  {
    key: "aliases",
    header: "Also written",
    render: (p) => (p.aliases.length > 0 ? <span className="hint">{p.aliases.join(", ")}</span> : DASH),
  },
  { key: "host", header: "Host", render: (p) => p.host ?? DASH },
  { key: "disposition", header: "Disposition", render: (p) => <DispositionBadge disposition={p.disposition} /> },
  { key: "radius", header: "Radius (R⊕)", num: true, render: (p) => <RadiusCell planet={p} /> },
  { key: "period", header: "Period (d)", num: true, render: (p) => fmtNum(p.period_days) },
  { key: "facility", header: "Discovered by", render: (p) => p.disc_facility ?? DASH },
  {
    key: "sources",
    header: "Archives",
    render: (p) =>
      p.sources.length > 0 ? (
        <span className="inline">
          {p.sources.map((s) => (
            <SourceBadge key={s} source={s} />
          ))}
        </span>
      ) : (
        DASH
      ),
  },
  {
    key: "conflicts",
    header: "Sources disagree on",
    render: (p) =>
      p.conflicts.length > 0 ? (
        <span className="badge badge--conflict">
          <span className="badge__glyph" aria-hidden="true" />
          {p.conflicts.map(attributeLabel).join(", ")}
        </span>
      ) : (
        <span className="muted">nothing</span>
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
