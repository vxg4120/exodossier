import { Link, useNavigate } from "react-router-dom";
import { getLightcurveResults, getLightcurveSummary } from "../api/client";
import type {
  LightcurveCohort,
  LightcurveResults,
  LightcurveRow,
  LightcurveSummary,
} from "../api/types";
import { useApi } from "../hooks/useApi";
import { useListParams } from "../hooks/useListParams";
import { useTabStrip } from "../hooks/useTabStrip";
import { fmtDate, fmtInt, fmtNum } from "../lib/format";
import { planetPath } from "../lib/planetLink";
import { tfopwgMeta } from "../lib/stories";
import { Panel } from "../components/Panel";
import { Cell, DataTable, Pager, pastTheEnd, type Column } from "../components/DataTable";
import { StatTile } from "../components/StatTile";
import { Async, EmptyState } from "../components/States";

const COHORT_TABS: { key: LightcurveCohort | null; label: string }[] = [
  { key: null, label: "All targets" },
  { key: "gold_planet", label: "Known planets" },
  { key: "gold_fp", label: "Known false positives" },
  { key: "discovery", label: "Discovery slice" },
];

const LIST = { limit: 40, filters: { cohort: COHORT_TABS.map((t) => t.key ?? "all") } };

/** Verdict -> the badge's own verdict family (a square glyph), never the disposition scale or
    the conflict amber, which mean planet status and cross-source disagreement elsewhere: a match
    is found, a harmonic or off-period signal partial, a non-result neutral, a failed run failed. */
const VERDICT_TONE: Record<string, string> = {
  recovered: "badge--verdict is-found",
  signal_at_catalog_period: "badge--verdict is-found",
  recovered_harmonic: "badge--verdict is-partial",
  signal_at_harmonic: "badge--verdict is-partial",
  signal: "badge--verdict is-partial",
  missed: "badge--verdict",
  no_signal: "badge--verdict",
  below_threshold: "badge--verdict",
  pending: "badge--verdict",
  running: "badge--verdict",
  not_processed: "badge--verdict is-failed",
};

const VERDICT_SHORT: Record<string, string> = {
  recovered: "Recovered",
  recovered_harmonic: "Harmonic",
  missed: "Missed",
  signal_at_catalog_period: "Signal at catalog P",
  signal_at_harmonic: "Signal at harmonic",
  signal: "Signal",
  no_signal: "No signal",
  below_threshold: "Below threshold",
  not_processed: "Run failed",
  running: "Running",
  pending: "Not run",
};

function VerdictBadge({ verdict }: { verdict: string }) {
  return (
    <span className={`badge ${VERDICT_TONE[verdict] ?? "badge--verdict"}`}>
      <span className="badge__glyph" aria-hidden="true" />
      {VERDICT_SHORT[verdict] ?? verdict}
    </span>
  );
}

export function Lightcurves() {
  const navigate = useNavigate();
  const list = useListParams(LIST);
  const cohort = list.filters.cohort === "all" ? null : list.filters.cohort;

  const summary = useApi<LightcurveSummary>(() => getLightcurveSummary(), []);
  // keep: the rows stay on screen, dimmed, while the next page loads, so the pager keeps focus;
  // keyed by the cohort, so a tab change shows the loader, not the old slice's rows under the new
  const page = useApi<LightcurveResults>(
    () => getLightcurveResults(LIST.limit, list.offset, cohort),
    [cohort, list.offset],
    { keep: true, keepKey: cohort },
  );
  // A TOI the current graph no longer resolves has no target page to open (see isLinkable below).
  const open = (r: LightcurveRow) => navigate(planetPath(r, r.name));

  // With nothing graded there is nothing to choose from: the empty state says it.
  const graded = summary.data?.state !== "empty";
  const strip = useTabStrip(cohort, summary.data);

  return (
    <div className="view fadein">
      <header className="vhead">
        <div>
          <h1 className="vhead__title">Light curves</h1>
          <p className="vhead__desc">
            An independent check on the catalogs. For a fixed slice of TOIs (TESS Objects of
            Interest), the pipeline downloads the TESS light curves from MAST and searches them for
            a periodic transit: by box least squares (BLS) across every sector and by transit least
            squares (TLS) on the longest single stretch, and in the discovery slice for a single
            dip too. Then it grades what it finds against the catalog period. It recovers or flags
            signals; it does not confirm or reject planets.
          </p>
        </div>
      </header>

      {summary.loading && !summary.data ? (
        <SummaryStrip />
      ) : (
        <Async state={summary}>
          {(s) => (graded ? <SummaryStrip s={s} /> : null)}
        </Async>
      )}

      <Panel title="Per-target results" flush>
        {graded ? (
          <div className="tabs" ref={strip}>
            {COHORT_TABS.map((t) => {
              const n =
                t.key === null ? summary.data?.targets : summary.data?.by_cohort[t.key]?.targets;
              return (
                <button
                  key={t.label}
                  type="button"
                  className={`tab${cohort === t.key ? " is-active" : ""}`}
                  aria-pressed={cohort === t.key}
                  onClick={() => list.openTab({ cohort: t.key ?? "all" })}
                >
                  {t.label}
                  {n !== undefined ? <span className="tab__count num">{fmtInt(n)}</span> : null}
                </button>
              );
            })}
          </div>
        ) : null}
        {summary.data && graded ? (
          <p className="conflict-headline">
            {cohort && summary.data.by_cohort[cohort]
              ? summary.data.by_cohort[cohort].description
              : summary.data.rules.statement}
          </p>
        ) : null}

        <Async state={page} loadingLabel="Loading results" loadingRows={10}>
          {(data) =>
            data.total === 0 && cohort && summary.data?.state === "ready" ? (
              <EmptyState
                title="No targets in this slice"
                message="The pipeline has results, but none of its targets fall in this slice."
              />
            ) : data.total === 0 ? (
              <EmptyState
                title="No pipeline results on this server yet"
                message={
                  summary.data && summary.data.lightcurve_files > 0
                    ? `${fmtInt(summary.data.lightcurve_files)} TESS light curves for ${fmtInt(
                        summary.data.lightcurve_stars,
                      )} stars are indexed (fetched ${fmtDate(
                        summary.data.last_fetch_at,
                      )}), but no target slice has been selected and processed against the current catalog graph. The table fills in after the next pipeline run.`
                    : "No light curves have been fetched or processed for this catalog yet. The table fills in after the next pipeline run."
                }
              />
            ) : (
              <>
                {pastTheEnd(data.rows.length, data.total) ? (
                  // a page past the end: the list shrank since it was counted
                  <EmptyState
                    title="Nothing on this page"
                    message="The list changed since it was counted. Go back a page."
                  />
                ) : (
                  <DataTable<LightcurveRow>
                    columns={COLUMNS}
                    rows={data.rows}
                    rowKey={(r) => r.target_id}
                    onRowClick={open}
                    isLinkable={(r) => r.candidate_id !== null}
                    stickyFirst
                  />
                )}
                <Pager
                  offset={list.offset}
                  limit={LIST.limit}
                  total={data.total}
                  shown={page.loading ? undefined : data.rows.length}
                  onOffset={list.setOffset}
                />
              </>
            )
          }
        </Async>
      </Panel>
    </div>
  );
}

/** "16/20" */
const outOf = (n: number, all: number) => (all ? `${n}/${all}` : "—");

/** What the run has found. Without its figures the tiles hold their place. */
function SummaryStrip({ s }: { s?: LightcurveSummary }) {
  const runtime = typeof s?.median_runtime_s === "number" ? Math.round(s.median_runtime_s) : null;
  return (
    <div className="grid grid--stats">
      <StatTile
        lead
        hero
        label="Known planets recovered"
        value={s ? outOf(s.gold_planets.recovered, s.gold_planets.targets) : "····"}
        sub={
          !s ? (
            "····"
          ) : s.gold_planets.targets ? (
            <>
              <span className="num">{s.gold_planets.recovered_exact}</span> at the catalog period
            </>
          ) : (
            "no graded run yet"
          )
        }
      />
      <StatTile
        label="False positives with a signal"
        value={s ? outOf(s.gold_false_positives.with_signal, s.gold_false_positives.targets) : "····"}
        sub="expected: eclipsing binaries dip too"
      />
      <StatTile
        label="Discovery signals"
        value={s ? outOf(s.discovery.with_signal, s.discovery.targets) : "····"}
        sub="long-period and single-transit TOIs"
      />
      <StatTile
        label="Targets processed"
        value={s ? outOf(s.processed, s.targets) : "····"}
        sub={
          !s ? (
            "····"
          ) : s.last_run_at ? (
            <>
              last run <span className="num">{fmtDate(s.last_run_at)}</span>
              {runtime !== null ? (
                <>
                  {" "}
                  · median <span className="num">{runtime}</span> s
                </>
              ) : null}
            </>
          ) : (
            <>
              <span className="num">{fmtInt(s.lightcurve_files)}</span> light curves indexed
            </>
          )
        }
      />
    </div>
  );
}

/** The TFOPWG disposition the slice was graded against, and today's when TFOPWG has changed it
    since, so a TOI confirmed after selection never reads as a candidate still: in the Overview's
    words, because the codes (KP, APC) say nothing to most visitors. Exported for its unit test. */
export function tfopwgLabel(
  r: Pick<LightcurveRow, "tfopwg_disp" | "tfopwg_disp_now">,
): [key: string | null, change?: string] {
  const [key, now] = [r.tfopwg_disp, r.tfopwg_disp_now].map((c) => (c ? tfopwgMeta(c).label : null));
  if (!key) return [now];
  return now && now !== key ? [key, `now ${now.toLowerCase()}`] : [key];
}

const COLUMNS: Column<LightcurveRow>[] = [
  {
    key: "target",
    header: "Target",
    render: (r) => (
      <span>
        {r.candidate_id !== null ? (
          <Link to={planetPath(r, r.name)} className="mono-hi" onClick={(e) => e.stopPropagation()}>
            {r.name}
          </Link>
        ) : (
          <span className="mono-hi">{r.name}</span>
        )}
        {r.toi && !r.name.includes(r.toi) ? <span className="hint"> TOI-{r.toi}</span> : null}
      </span>
    ),
  },
  {
    key: "verdict",
    header: "Result",
    // what the page is for stands beside the name, with its note under it, and then the figures it
    // was graded on. As the last two of nine columns, the note was off the right edge of a 1280px
    // screen, and the result off a tablet's.
    render: (r) => {
      const note = resultNote(r);
      return (
        <>
          <VerdictBadge verdict={r.verdict} />{" "}
          {/* a wrapped line never starts with the "d" of the number before it */}
          {note ? (
            <span className="wrap-cell result-note">{note.replace(/(\d) d\b/g, "$1\u00a0d")}</span>
          ) : null}
        </>
      );
    },
  },
  {
    key: "pk",
    header: "Catalog P (d)",
    num: true,
    // 0 as well as null: ExoFOP writes 0 for a period it does not know, and an older API sent it on
    render: (r) =>
      r.known_period_days ? (
        <span className="num">{fmtNum(r.known_period_days, 4)}</span>
      ) : (
        <span className="hint">not known</span>
      ),
  },
  {
    key: "pr",
    header: "Found P (d)",
    num: true,
    render: (r) => <span className="num">{fmtNum(r.best?.period_days, 4)}</span>,
  },
  {
    key: "snr",
    header: "SNR",
    num: true,
    render: (r) => <span className="num">{fmtNum(r.best?.snr, 3)}</span>,
  },
  {
    key: "method",
    header: "Method",
    render: (r) => <Cell>{r.best?.method.toUpperCase()}</Cell>,
  },
  {
    key: "disp",
    // which slice a target is in follows from it: planets, false positives, candidates
    header: "Disposition",
    render: (r) => {
      const [key, change] = tfopwgLabel(r);
      return (
        <span
          title={
            change
              ? `ExoFOP's TOI list of July 15, 2026, which is the answer key this slice is graded against, gave ${r.tfopwg_disp}, and today's list gives ${r.tfopwg_disp_now}.`
              : undefined
          }
        >
          <Cell>{key}</Cell>
          {change ? <br /> : null}
          {change}
        </span>
      );
    },
  },
];

/** The multiples and fractions of the catalog period that the grading accepts as a harmonic
    (HARMONICS in quality/recovery_report.py). */
const HARMONIC_WORDS: [ratio: number, words: string][] = [
  [2, "twice"],
  [1 / 2, "half"],
  [3, "three times"],
  [1 / 3, "a third of"],
  [3 / 2, "1.5 times"],
  [2 / 3, "two thirds of"],
];

/** What stands under a result: why a planet was missed or a run failed, which harmonic a match is
    at, why a TOI has no catalog period, and the strongest single dip. Null when there is nothing
    to add. Exported for its unit test. */
export function resultNote(
  r: Pick<LightcurveRow, "reason" | "match" | "stratum" | "known_period_days" | "single_event">,
): string | null {
  if (r.reason) return r.reason;
  const parts: string[] = [];
  if (r.match && r.match !== 1) {
    const words = HARMONIC_WORDS.find(([ratio]) => Math.abs(ratio - (r.match ?? 0)) < 0.001)?.[1];
    parts.push(`found at ${words ?? `${fmtNum(r.match, 3)} times`} the catalog period`);
  }
  if (!r.known_period_days && r.stratum === "single_transit") {
    parts.push("only one transit was seen");
  }
  const dip = r.single_event?.snr;
  if (dip !== null && dip !== undefined) parts.push(`single dip SNR ${fmtNum(dip, 3)}`);
  return parts.length ? parts.join("; ") : null;
}
