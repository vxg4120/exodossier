import { useLayoutEffect, useRef } from "react";
import { Link, useNavigate } from "react-router-dom";
import { conflictsCsvUrl, getConflicts, getStats } from "../api/client";
import type {
  BySourceDisposition,
  BySourceRange,
  ConflictFilters,
  ConflictRow,
  ConflictsResponse,
} from "../api/types";
import { useApi } from "../hooks/useApi";
import { useListParams } from "../hooks/useListParams";
import { useSearchBox } from "../hooks/useSearchBox";
import { fmtInt, fmtNum } from "../lib/format";
import { plural } from "../lib/stories";
import { CONFLICT_TABS, dramaticCounterpart, type ConflictTab } from "../lib/conflicts";
import { dispositionMeta } from "../lib/dispositions";
import { fmtSigma, SURE, tensionNote } from "../lib/margins";
import { planetPath } from "../lib/planetLink";
import { revealActive } from "../lib/revealFocus";
import { Panel } from "../components/Panel";
import { DataTable, Pager, pastTheEnd, type Column } from "../components/DataTable";
import { DispositionBadge } from "../components/DispositionBadge";
import { Async, EmptyState } from "../components/States";

const LIST = {
  limit: 40,
  filters: { tab: CONFLICT_TABS.map((t) => t.key), dramatic: ["false", "true"], sigma: ["", String(SURE)] },
} as const;

export function Conflicts() {
  const navigate = useNavigate();
  const list = useListParams(LIST);
  const tab = CONFLICT_TABS.find((t) => t.key === list.filters.tab)!;
  const q = list.q.trim();
  // only the first list has the dramatic kind and only the others have margins, whatever an address
  // asks of them
  const verdicts = tab.key === "disposition";
  const dramatic = verdicts && list.filters.dramatic === "true";
  const minSigma = verdicts ? 0 : Number(list.filters.sigma);
  const [typed, setTyped] = useSearchBox(list.q, list.search);

  const stats = useApi(() => getStats(), []);
  // keep: the rows stay on screen, dimmed, while the next page loads, so the pager keeps focus;
  // keyed by the tab, so a tab change shows the loader, not the old tab's rows under new headers
  const page = useApi<ConflictsResponse>(
    () => getConflicts(tab.key, LIST.limit, list.offset, { q, dramatic, minSigma }),
    [tab.key, list.offset, q, dramatic, minSigma],
    { keep: true, keepKey: tab.key },
  );
  const counts = stats.data?.conflicts;
  const open = (r: ConflictRow) => navigate(planetPath(r, r.target));

  const strip = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => revealActive(strip.current!, 32), [tab, counts]);

  return (
    <div className="view fadein">
      <header className="vhead">
        <div>
          <h1 className="vhead__title">Conflicts</h1>
          <p className="vhead__desc">
            The browsable corpus of cross-source disagreement — the same star or candidate described
            differently by ExoFOP, the NASA TOI table, the Kepler KOI table, and the Archive&rsquo;s
            per-publication and composite tables. Every row deep-links to the full provenance.
          </p>
        </div>
      </header>

      <Panel title="Cross-source conflicts" flush>
        <div className="tabs" ref={strip}>
          {CONFLICT_TABS.map((t) => {
            const count = counts?.[t.statsKey];
            return (
              <button
                key={t.key}
                type="button"
                className={`tab${tab === t ? " is-active" : ""}`}
                aria-pressed={tab === t}
                onClick={() =>
                  list.openTab({
                    tab: t.key,
                    dramatic: "false",
                    sigma: t.key === "disposition" ? "" : list.filters.sigma,
                  })
                }
              >
                {t.tabLabel}
                {count !== undefined ? (
                  <span className="tab__count num">{fmtInt(count)}</span>
                ) : null}
              </button>
            );
          })}
        </div>

        <p className="conflict-headline">{tab.headline}</p>

        <div className="listbar">
          <div className="searchbar">
            <span className="searchbar__prompt" aria-hidden="true">
              ⌕
            </span>
            <input
              type="search"
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              placeholder="Filter by planet or host"
              aria-label="Filter the list by planet, host or catalog number"
              maxLength={100}
              autoComplete="off"
              spellCheck={false}
            />
          </div>
          <label className="check">
            <input
              type="checkbox"
              checked={dramatic || minSigma > 0}
              onChange={({ target: { checked } }) =>
                list.openTab(verdicts ? { dramatic: checked ? "true" : "false" } : { sigma: checked ? `${SURE}` : "" })
              }
            />
            {verdicts ? "False positive against confirmed only" : `Only gaps the margins do not explain (${SURE}σ or more)`}
          </label>
        </div>

        <Async state={page} loadingLabel="Loading conflicts" loadingRows={10}>
          {(data) => (
            <>
              <ListLine tab={tab} data={data} filters={{ q, dramatic, minSigma }} />
              {data.total === 0 ? (
                <NoRows q={q} dramatic={dramatic} minSigma={minSigma} />
              ) : pastTheEnd(data.rows.length, data.total) ? (
                // a page past the end: the list shrank since it was counted
                <EmptyState
                  title="Nothing on this page"
                  message="The list changed since it was counted. Go back a page."
                />
              ) : (
                <DataTable<ConflictRow>
                  columns={verdicts ? DISPOSITION_COLS : numericCols(tab.unit!)}
                  rows={data.rows}
                  rowKey={(r) => r.candidate_id}
                  onRowClick={open}
                  stickyFirst
                />
              )}
              {data.total > 0 ? (
                <Pager
                  offset={list.offset}
                  limit={LIST.limit}
                  total={data.total}
                  shown={page.loading ? undefined : data.rows.length}
                  onOffset={list.setOffset}
                />
              ) : null}
            </>
          )}
        </Async>
      </Panel>
    </div>
  );
}

/** How much of the list the filters keep, the day and the sources of what it says, and the same
    rows as a file. An API from before the filters does not count the whole list; it has not applied
    them either, and has no file. */
function ListLine({
  tab,
  data,
  filters,
}: {
  tab: ConflictTab;
  data: ConflictsResponse;
  filters: ConflictFilters;
}) {
  const whole = data.unfiltered_total;
  const filtered = Boolean(filters.q || filters.dramatic || filters.minSigma);
  const csv = conflictsCsvUrl(tab.key, filters);
  return (
    <div className="listline">
      <p>
        {/* a status region: a screen reader hears what a filter leaves */}
        <span className="listline__count" role="status">
          {filtered && whole !== undefined
            ? `${fmtInt(data.total)} of ${plural(whole, ...tab.row)}`
            : plural(data.total, ...tab.row)}
        </span>
        {filtered && whole === undefined
          ? ". The filter does not work at the moment, so this is the whole list."
          : null}
        {data.as_of ? ` as of ${data.as_of}, from the NASA Exoplanet Archive and ExoFOP` : null}
      </p>
      {csv && whole !== undefined && data.total > 0 ? (
        <a className="btn" href={csv} download>
          Download CSV ({plural(data.total, "row", "rows")})
        </a>
      ) : null}
    </div>
  );
}

/** A list with nothing in it. For a name that was typed, mostly because the sources agree on it. */
function NoRows({ q, dramatic, minSigma }: Required<ConflictFilters>) {
  if (!q)
    return (
      <EmptyState
        title="Nothing in this list"
        message={
          dramatic
            ? "No catalog confirms what another calls a false positive."
            : minSigma
              ? `No two values in it have margins that leave them ${minSigma}σ apart.`
              : "The sources agree on every value they share."
        }
      />
    );
  return (
    <EmptyState
      title={
        <>
          Nothing in this list for <q className="state__q">{q}</q>
        </>
      }
      message={
        <>
          {dramatic
            ? "It has only false positives that another catalog confirms. "
            : minSigma
              ? "It has only values whose margins do not explain the gap. "
              : "Planets that the sources agree on are not in it. "}
          <Link to={`/search?q=${encodeURIComponent(q)}`}>Search the whole catalog</Link> to see what
          each source says.
        </>
      }
    />
  );
}

function BySourceDispositions({ rows }: { rows: BySourceDisposition[] }) {
  return (
    <div className="bysrc">
      {rows.map((b, i) => (
        <span className="bysrc__item" key={`${b.source}-${i}`}>
          <span className="bysrc__src">{b.source}</span>
          <span className="bysrc__v">{dispositionMeta(b.disposition).label}</span>
        </span>
      ))}
    </div>
  );
}

function BySourceRanges({ rows }: { rows: BySourceRange[] }) {
  return (
    <div className="bysrc">
      {rows.map((b, i) => {
        // Compare the rendered figures: values that agree at display precision are one value.
        const lo = fmtNum(b.min);
        const hi = fmtNum(b.max);
        return (
          <span className="bysrc__item" key={`${b.source}-${i}`}>
            <span className="bysrc__src">{b.source}</span>
            <span className="bysrc__v">
              {lo === hi ? lo : `${lo}–${hi}`}
              {b.n > 1 ? ` (${b.n})` : ""}
            </span>
          </span>
        );
      })}
    </div>
  );
}

/** The row deep-links as a whole (click, Enter); the name is also a real link, so the page can
    be opened in a new tab and a screen reader hears where the row goes. */
function TargetLink({ row }: { row: ConflictRow }) {
  return (
    <Link to={planetPath(row, row.target)} className="mono-hi" onClick={(e) => e.stopPropagation()}>
      {row.target}
    </Link>
  );
}

/** The first column. A row that the filter found by another name says which. */
function Candidate({ row }: { row: ConflictRow }) {
  return (
    <>
      <TargetLink row={row} />
      {row.found_as ? <span className="hint cell-note">{row.found_as}</span> : null}
    </>
  );
}

// What a list is about stands next to the pinned name: a phone has room for that and not for the
// host as well, which mostly is the name without its letter.
const DISPOSITION_COLS: Column<ConflictRow>[] = [
  { key: "target", header: "Candidate", render: (r) => <Candidate row={r} /> },
  {
    key: "resolved",
    header: "Resolved",
    render: (r) => <DispositionBadge disposition={typeof r.resolved === "string" ? r.resolved : null} />,
  },
  {
    key: "kind",
    header: "Flag",
    render: (r) =>
      r.dramatic ? (
        <span className="badge badge--conflict">
          <span className="badge__glyph" aria-hidden="true" />
          FP vs {dramaticCounterpart(r.dispositions).toLowerCase()}
        </span>
      ) : null,
  },
  { key: "host", header: "Host", render: (r) => r.host },
  {
    key: "who",
    header: "Who says what",
    render: (r) => <BySourceDispositions rows={(r.by_source as BySourceDisposition[]) ?? []} />,
  },
];

/** The two values a row's σ is about, where they are not the ends of its range: beside "0.47 – 35.25"
    a 7.1σ is taken for theirs, and a phone shows no tooltip. */
function sigmaOf({ tension, min, max }: ConflictRow) {
  if (!tension) return null;
  const pair = `${fmtNum(tension.low.value)} and ${fmtNum(tension.high.value)}`;
  return pair === `${fmtNum(min)} and ${fmtNum(max)}` ? null : <span className="hint cell-note">{pair}</span>;
}

function numericCols(unit: string): Column<ConflictRow>[] {
  return [
    { key: "target", header: "Candidate", render: (r) => <Candidate row={r} /> },
    {
      key: "spread",
      header: "Spread",
      num: true,
      render: (r) => (
        <span className="num" style={{ color: "var(--conflict)" }}>
          {r.spread_pct == null ? "—" : `${Number(r.spread_pct).toFixed(1)}%`}
        </span>
      ),
    },
    {
      key: "range",
      header: `Range (${unit})`,
      num: true,
      render: (r) =>
        r.min == null || r.max == null ? (
          <span className="dash">—</span>
        ) : (
          <>
            <span className="num">{`${fmtNum(r.min)} – ${fmtNum(r.max)}`}</span>
            {r.times ? <span className="hint cell-note">{r.times} times</span> : null}
          </>
        ),
    },
    {
      key: "sigma",
      // the headers are in capitals, and a capital σ is a sum
      header: <>Apart (<span className="as-is">σ</span>)</>,
      num: true,
      render: (r) =>
        r.tension ? (
          <>
            <span
              className="num"
              style={r.tension.sigma >= SURE ? { color: "var(--conflict)" } : undefined}
              title={tensionNote(r.tension) ?? undefined}
            >
              {fmtSigma(r.tension.sigma)}
            </span>
            {sigmaOf(r)}
          </>
        ) : (
          <span className="dash" title="No two of the values that are too far apart have margins">
            —
          </span>
        ),
    },
    { key: "host", header: "Host", render: (r) => r.host },
    {
      key: "who",
      header: "Who says what",
      render: (r) => <BySourceRanges rows={(r.by_source as BySourceRange[]) ?? []} />,
    },
  ];
}
