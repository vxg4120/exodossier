import { useLayoutEffect, useRef } from "react";
import { Link } from "react-router-dom";
import { getPapers, PAPERS_FEED } from "../api/client";
import type { AddedPlanet, LatestPapers, PaperAttribute } from "../api/types";
import { useApi } from "../hooks/useApi";
import { useListParams } from "../hooks/useListParams";
import { fmtInt } from "../lib/format";
import { SURE } from "../lib/margins";
import { largestFirst } from "../lib/newpapers";
import { revealActive } from "../lib/revealFocus";
import { fmtDay, fmtDayBefore, plural } from "../lib/stories";
import { DataTable, Pager, pastTheEnd, type Column } from "../components/DataTable";
import { Panel } from "../components/Panel";
import {
  ChangedNumbers,
  ChangesHeadline,
  CitedDebut,
  FirstNumbers,
  NumberCell,
  PlanetCell,
  releasedColumn,
} from "../components/PaperNumbers";
import { Async, EmptyState } from "../components/States";

const LIST = {
  limit: 40,
  filters: { tab: ["changed", "first", "new"], sigma: ["", String(SURE)], sort: ["newest", "largest"] },
} as const;

type Tab = (typeof LIST.filters.tab)[number];

const TABS: Record<Tab, { label: string; row: [one: string, many: string]; none: string }> = {
  changed: {
    label: "Changed numbers",
    row: ["change", "changes"],
    none: "No paper that is new in the archive moved a number by 1% or more.",
  },
  first: {
    label: "First numbers",
    row: ["first number", "first numbers"],
    none: "Every number in the new papers is one that another paper gave before.",
  },
  new: {
    label: "New planets",
    row: ["new planet", "new planets"],
    none: "No new paper confirmed a planet that was not known before.",
  },
};

const margins = ({ changed }: LatestPapers) => changed.filter((r) => (r.sigma ?? 0) >= SURE);

/** What the papers that NASA's archive took in lately say of the planets (api/papers.py). */
export function Papers() {
  const list = useListParams(LIST);
  const papers = useApi<LatestPapers>(() => getPapers(), []);
  const { tab } = list.filters;

  const strip = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => revealActive(strip.current!, 32), [tab, papers.data]);

  return (
    <div className="view fadein">
      <header className="vhead">
        <div>
          <h1 className="vhead__title">What new papers changed</h1>
          <p className="vhead__desc">
            About once a week NASA&rsquo;s Exoplanet Archive adds the numbers of more papers. This page
            sets what came in over the last three months beside what was there before.
          </p>
        </div>
      </header>

      <Panel
        title="From the newest papers"
        meta={
          PAPERS_FEED ? (
            <a href={PAPERS_FEED} title="The news of each day of release, for a feed reader">
              Atom feed
            </a>
          ) : undefined
        }
        flush
      >
        <div className="tabs" ref={strip}>
          {LIST.filters.tab.map((key) => (
            <button
              key={key}
              type="button"
              className={`tab${tab === key ? " is-active" : ""}`}
              aria-pressed={tab === key}
              onClick={() => list.openTab({ tab: key })}
            >
              {TABS[key].label}
              <Count papers={papers.data} tab={key} />
            </button>
          ))}
        </div>
        <Async state={papers} loadingLabel="Reading the new papers" loadingRows={10}>
          {(data) =>
            data.as_of === null ? (
              <EmptyState title="No papers yet" message="They come with the next nightly update." />
            ) : (
              <>
                <p className="conflict-headline">
                  <Headline tab={tab} data={data} />
                </p>
                <Rows data={data} list={list} />
              </>
            )
          }
        </Async>
      </Panel>

      {/* below the list: before it is there, the reader would lose it again as the rows arrive */}
      {papers.data ? <HowToRead /> : null}
    </div>
  );
}

/** How long a list is. As long as nobody knows, the tab keeps the room for it; a zero would say
    that nothing changed. */
function Count({ papers, tab }: { papers: LatestPapers | null; tab: Tab }) {
  if (papers?.as_of === null) return null;
  return (
    <span className="tab__count num" style={papers ? undefined : { visibility: "hidden" }}>
      {papers ? fmtInt(papers[tab].length) : "00"}
    </span>
  );
}

function Headline({ tab, data }: { tab: Tab; data: LatestPapers }) {
  const { changed, first, new: added } = data;
  if (tab === "changed")
    return (
      <>
        <ChangesHeadline
          of={{
            changed: changed.length,
            changed_planets: new Set(changed.map((r) => r.candidate_id)).size,
            unexplained: margins(data).length,
          }}
        />{" "}
        The margin after ± is how far off a number probably is; σ weighs the step against both margins.
      </>
    );
  if (tab === "first")
    return (
      <>
        {plural(first.length, "number", "numbers")} that the archive has from no earlier paper, other
        than as a limit, or as the least that a mass can be. Some may be new only to the archive: a
        paper can repeat what another one measured.
      </>
    );
  return (
    <>
      {plural(added.length, "planet", "planets")} that no paper in the archive confirmed before, each
      with the numbers of the paper that did.
    </>
  );
}

function HowToRead() {
  return (
    <Panel title="How to read this">
      <div className="prose">
        <p>
          <strong>Before</strong> is the number of the most recent earlier paper that gives one. A
          mass is set beside a mass, and a minimum mass, which is what the wobble of a star gives,
          beside a minimum mass. A new minimum mass is left out where an earlier paper gave the mass
          itself, and so are limits. M⊕ and R⊕ are the mass and the radius of Earth, and d is days.
        </p>
        <p>
          <strong>Apart</strong> weighs the step against the margins of both numbers: from {SURE}σ on,
          they do not explain it. A new number is not a better one.
        </p>
        <p>
          <strong>Released</strong> is the day on which the archive added the numbers, which can be
          long after the paper came out. An entry that it has corrected since carries a new day; then
          &ldquo;by&rdquo; gives the day of the oldest copy of the archive&rsquo;s table that this site
          keeps with it.
        </p>
        <p>
          A planet&rsquo;s own page sets all sources side by side, not two papers, and may show
          another number first: for its own list NASA&rsquo;s archive starts from one paper for each
          planet and fills the gaps from others. <Link to="/about">About this site</Link> says more.
        </p>
      </div>
    </Panel>
  );
}

function Rows({ data, list }: { data: LatestPapers; list: ReturnType<typeof useListParams<typeof LIST>> }) {
  const { tab, sort, sigma } = list.filters;
  const { as_of: asOf } = data;
  const changed = sigma ? margins(data) : data.changed;
  const total = tab === "changed" ? changed.length : data[tab].length;
  const page = <Row,>(rows: Row[]) => rows.slice(list.offset, list.offset + LIST.limit);
  const shown = Math.max(0, Math.min(LIST.limit, total - list.offset));
  const filtered = tab === "changed" && sigma !== "";
  return (
    <>
      <div className="listline">
        <p>
          <span className="listline__count" role="status">
            {filtered ? `${fmtInt(total)} of ` : null}
            {plural(data[tab].length, ...TABS[tab].row)}
          </span>{" "}
          in papers released from {fmtDayBefore(data.since, asOf)} to {fmtDay(asOf, true)}
        </p>
        {tab === "changed" && (data.changed.length > 1 || filtered) ? (
          <>
            <label className="check">
              <input
                type="checkbox"
                checked={filtered}
                onChange={(e) => list.openTab({ sigma: e.target.checked ? `${SURE}` : "" })}
              />
              Only steps the margins do not explain ({SURE}σ or more)
            </label>
            <label className="check">
              <input
                type="checkbox"
                checked={sort === "largest"}
                onChange={(e) => list.openTab({ sort: e.target.checked ? "largest" : "newest" })}
              />
              Largest change in percent first
            </label>
          </>
        ) : null}
      </div>
      {total === 0 ? (
        <EmptyState
          title="Nothing in this list"
          message={filtered && data.changed.length > 0 ? `None of the changes is ${SURE}σ or more.` : TABS[tab].none}
        />
      ) : pastTheEnd(shown, total) ? (
        <EmptyState title="Nothing on this page" message="The list is shorter than that. Go back a page." />
      ) : tab === "changed" ? (
        <ChangedNumbers rows={page(sort === "largest" ? largestFirst(changed) : changed)} asOf={asOf} />
      ) : tab === "first" ? (
        <FirstNumbers rows={page(data.first)} asOf={asOf} />
      ) : (
        <DataTable
          columns={[...NEW, releasedColumn<AddedPlanet>(asOf)]}
          rows={page(data.new)}
          rowKey={(r) => r.candidate_id}
          stickyFirst
          phoneBlocks
        />
      )}
      {total > LIST.limit || (total > 0 && list.offset > 0) ? (
        <Pager offset={list.offset} limit={LIST.limit} total={total} shown={shown} onOffset={list.setOffset} />
      ) : null}
    </>
  );
}

function numberColumn(attribute: PaperAttribute, name: string, unit: string): Column<AddedPlanet> {
  return {
    key: attribute,
    header: (
      <>
        {name} (<span className="as-is">{unit}</span>)
      </>
    ),
    label: `${name.toLowerCase()} (${unit})`,
    num: true,
    render: ({ numbers: { [attribute]: number } }) =>
      number ? <NumberCell of={number} attribute={attribute} /> : <span className="dash">—</span>,
  };
}

const NEW: Column<AddedPlanet>[] = [
  { key: "planet", header: "Planet", render: (r) => <PlanetCell row={r} /> },
  numberColumn("planet_radius_re", "Radius", "R⊕"),
  numberColumn("planet_mass_me", "Mass", "M⊕"),
  numberColumn("period_days", "Period", "d"),
  {
    key: "paper",
    header: "Paper",
    render: (r) => (
      <span className="cell-cite paper-cell">
        <CitedDebut planet={r} />
      </span>
    ),
  },
];
