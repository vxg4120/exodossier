import { Link } from "react-router-dom";
import { searchTargets } from "../api/client";
import type { SearchResponse } from "../api/types";
import { useApi } from "../hooks/useApi";
import { useListParams } from "../hooks/useListParams";
import { useSearchBox } from "../hooks/useSearchBox";
import { planetPath } from "../lib/planetLink";
import { Panel } from "../components/Panel";
import { DispositionBadge } from "../components/DispositionBadge";
import { EmptyState, ErrorState, Loading } from "../components/States";

/** The API answers at most this many rows (api/routers/search.py), with no total. A row can be a
    candidate or a false positive, so their number is never called one of planets. */
const SEARCH_CAP = 50;
const LIST = { limit: SEARCH_CAP };

/* Each says what sources that count disagree about today, checked claim by claim. The rebuild can
   settle one: tests/test_finding_planets.py reads them against a built catalog. */
const EXAMPLES = [
  { planet: "TOI-1836 c", about: "FALSE POSITIVE vs CONFIRMED" },
  { planet: "Kepler-1517 b", about: "confirmed by Kepler, a false positive to TESS" },
  { planet: "55 Cnc e", about: "a year of 18 hours or of 2.8 days" },
  { planet: "Kepler-444 e", about: "0.5 or 86.5 times Earth’s radius" },
  { planet: "K2-52 b", about: "a host star at 3,260 K or at 7,147 K" },
];

export function Search() {
  const list = useListParams(LIST);
  const [query, setQuery] = useSearchBox(list.q, list.search);

  // The hits stay while the next search is on its way. The answer names what it was asked for, so
  // what is said about them never describes the one that is still loading.
  const search = useApi(
    () => (list.q.trim() ? searchTargets(list.q) : Promise.resolve(null)),
    [list.q],
    { keep: true },
  );

  return (
    <div className="view fadein">
      <header className="vhead">
        <div>
          <h1 className="vhead__title">Search</h1>
          <p className="vhead__desc">
            Find a planet or a candidate by its name, by its star, or by a TOI, CTOI, KOI, TIC or KIC
            number. A star finds every planet and candidate it hosts. Each result opens a page with
            all the names it goes by and what every source says about it.
          </p>
        </div>
      </header>

      <div className="searchbar">
        <span className="searchbar__prompt" aria-hidden="true">
          ⌕
        </span>
        <input
          type="search"
          enterKeyHint="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="e.g. TRAPPIST-1, TOI-1836, Kepler-1517 b, K03728.01, TIC 278892590"
          aria-label="Search planets, candidates and stars"
          autoComplete="off"
          spellCheck={false}
        />
      </div>

      <Panel
        title="Results"
        meta={<span role="status">{hitsLabel(search.data)}</span>}
        flush
      >
        <Results
          query={list.q.trim()}
          found={search.data}
          loading={search.loading}
          error={search.error}
          reload={search.reload}
        />
      </Panel>
    </div>
  );
}

function hitsLabel(found: SearchResponse | null): string {
  if (!found) return "";
  return found.count >= SEARCH_CAP ? `first ${SEARCH_CAP} · narrow the search` : `${found.count} found`;
}

function Examples() {
  return (
    <div className="results-empty">
      <span className="label">Try an example</span>
      <ul className="example-list">
        {EXAMPLES.map((e) => (
          <li key={e.planet}>
            <Link to={planetPath(e.planet)}>
              {e.planet} · {e.about}
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** The result list's states. Exported for the unit tests. */
export function Results({
  query,
  found,
  loading,
  error,
  reload,
}: {
  /** what is asked for now */
  query: string;
  /** the last answer, which can still be the one to the search before */
  found: SearchResponse | null;
  loading: boolean;
  error: string | null;
  /** Re-runs the search: retyping the same query does not, so the error state offers it. */
  reload: () => void;
}) {
  if (!query) return <Examples />;
  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (!found) return <Loading label="Searching" rows={4} />;
  return (
    <div className={loading ? "reloading" : undefined} aria-busy={loading || undefined}>
      {found.results.length === 0 ? (
        // Echo the query (in its own case: the title is uppercased), say how a name and a number are
        // written, and put the examples back: the placeholder that listed some is gone by now.
        <>
          <EmptyState
            title={
              <>
                No matches for <q className="state__q">{found.query.trim()}</q>
              </>
            }
            message="Write a planet as its star’s name and a letter, like Kepler-452 b, and a number with its catalog in front, like TIC 278892590. Capitals, blanks and hyphens make no difference."
          />
          <Examples />
        </>
      ) : (
        <ul className="results">
          {found.results.map((r) => (
            <li key={r.candidate_id}>
              <Link to={planetPath(r, r.target)} className="result-row">
                <span className="result-row__name">{r.target}</span>
                <span className="result-row__meta">
                  {/* a star's name beside the star: Pollux is not what its planet is called */}
                  {r.found_as && !r.found_as_host ? `found as ${r.found_as} · ` : null}
                  <span className="muted">{r.host}</span>
                  {r.found_as && r.found_as_host ? `, found as ${r.found_as}` : null}
                  {/* most hosts of a candidate have no other name than their TIC number */}
                  {r.tic_id && r.host !== `TIC ${r.tic_id}` ? (
                    <>
                      {" · "}
                      <span className="num">TIC {r.tic_id}</span>
                    </>
                  ) : null}
                </span>
                <DispositionBadge disposition={r.disposition} />
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
