import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { searchTargets } from "../api/client";
import type { SearchResult } from "../api/types";
import { useApi } from "../hooks/useApi";
import { fmtInt } from "../lib/format";
import { Panel } from "../components/Panel";
import { DispositionBadge } from "../components/DispositionBadge";
import { EmptyState, ErrorState, Loading } from "../components/States";

/** The API answers at most this many hits (api/routers/search.py), with no total. */
const SEARCH_CAP = 50;

const EXAMPLES = [
  { q: "K2-52", label: "K2-52 · Teff conflict (3260 K vs 7147 K)" },
  { q: "Kepler-1517 b", label: "Kepler-1517 b · FALSE POSITIVE vs CONFIRMED" },
  { q: "TOI-1836", label: "TOI-1836 · disposition fight" },
  { q: "Kepler-444 e", label: "Kepler-444 e · radius conflict (0.5 vs 86.5 Earth radii)" },
  { q: "55 Cnc", label: "55 Cnc · a bright multi-planet host" },
];

export function Search() {
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const [debounced, setDebounced] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setDebounced(query), 180);
    return () => clearTimeout(t);
  }, [query]);

  const search = useApi(
    () => (debounced.trim() ? searchTargets(debounced) : Promise.resolve(null)),
    [debounced],
  );

  return (
    <div className="view fadein">
      <header className="vhead">
        <div>
          <h1 className="vhead__title">Search</h1>
          <p className="vhead__desc">
            Resolve any star or candidate by TIC, TOI, CTOI, KOI, planet name or host name. A host
            match returns every candidate in the system. Pick a result to open its full provenance —
            the crosswalk and the who-says-what table.
          </p>
        </div>
      </header>

      <div className="searchbar">
        <span className="searchbar__prompt" aria-hidden="true">
          ⌕
        </span>
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="e.g. TRAPPIST-1, TOI-1836, Kepler-1517 b, K03728.01, TIC 278892590"
          aria-label="Search stars and candidates"
          autoComplete="off"
          spellCheck={false}
        />
      </div>

      <Panel
        title="Results"
        meta={
          search.data
            ? search.data.count >= SEARCH_CAP
              ? `first ${fmtInt(SEARCH_CAP)} hits · narrow the search`
              : `${fmtInt(search.data.count)} hits`
            : undefined
        }
        flush
      >
        <Results
          query={debounced.trim()}
          loading={search.loading}
          error={search.error}
          results={search.data?.results ?? []}
          onPick={(id) => navigate(`/target/${id}`)}
          reload={search.reload}
        />
      </Panel>
    </div>
  );
}

function Examples() {
  return (
    <div className="results-empty">
      <span className="label">Try an example</span>
      <ul className="example-list">
        {EXAMPLES.map((e) => (
          <li key={e.q}>
            <Link to={`/target/${encodeURIComponent(e.q)}`}>{e.label}</Link>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** The result list's states. Exported for the unit tests. */
export function Results({
  query,
  loading,
  error,
  results,
  onPick,
  reload,
}: {
  query: string;
  loading: boolean;
  error: string | null;
  results: SearchResult[];
  onPick: (id: number) => void;
  /** Re-runs the search: retyping the same query does not, so the error state offers it. */
  reload: () => void;
}) {
  if (!query) return <Examples />;
  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (loading) return <Loading label="Searching" rows={4} />;
  if (results.length === 0)
    // Echo the query (in its own case: the title is uppercased), say which forms resolve, and put
    // the examples back — the placeholder that listed them is gone once something is typed.
    return (
      <>
        <EmptyState
          title={
            <>
              No matches for <q className="state__q">{query}</q>
            </>
          }
          message="Search takes a TIC, TOI, CTOI or KOI number, a planet name or a host name — e.g. TIC 278892590, TOI-1836, K03728.01, Kepler-1517 b or TRAPPIST-1."
        />
        <Examples />
      </>
    );

  return (
    <ul className="results">
      {results.map((r) => (
        <li key={r.candidate_id}>
          <button className="result-row" onClick={() => onPick(r.candidate_id)}>
            <span className="result-row__name">{r.target}</span>
            <span className="result-row__meta">
              <span className="muted">{r.host}</span>
              {r.tic_id ? (
                <>
                  {" · "}
                  <span className="num">TIC {r.tic_id}</span>
                </>
              ) : null}
            </span>
            <DispositionBadge disposition={r.disposition} />
          </button>
        </li>
      ))}
    </ul>
  );
}
