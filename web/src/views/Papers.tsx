import { useLayoutEffect, useRef } from "react";
import { getPapers } from "../api/client";
import type { AddedPlanet, LatestPapers, PaperAttribute } from "../api/types";
import { useApi } from "../hooks/useApi";
import { useListParams } from "../hooks/useListParams";
import { SURE } from "../lib/margins";
import { changesHeadline, largestFirst } from "../lib/newpapers";
import { qualifierTag, qualifierTitle } from "../lib/qualifiers";
import { revealActive } from "../lib/revealFocus";
import { fmtDay, plural } from "../lib/stories";
import { DataTable, Pager, pastTheEnd, type Column } from "../components/DataTable";
import { Panel } from "../components/Panel";
import { ChangedNumbers, Cited, FirstNumbers, NumberCell, PlanetCell, releasedColumn } from "../components/PaperNumbers";
import { Async, EmptyState } from "../components/States";

const LIST = {
  limit: 40,
  filters: { tab: ["changed", "first", "new"], sort: ["newest", "largest"] },
} as const;

type Tab = (typeof LIST.filters.tab)[number];

const TABS: Record<Tab, { label: string; row: [one: string, many: string]; none: string }> = {
  changed: {
    label: "Changed numbers",
    row: ["change", "changes"],
    none: "No new paper moved a number of a known planet by 1% or more.",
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
            About once a week NASA&rsquo;s Exoplanet Archive adds the numbers of new papers to its
            table. This page sets those of the last three months beside what earlier papers said:
            which known planets got another mass, size or orbital period, which got their first one,
            and which planets are new.
          </p>
        </div>
      </header>

      <Panel title="From the newest papers" flush>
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
              {papers.data ? <span className="tab__count num">{papers.data[key].length}</span> : null}
            </button>
          ))}
        </div>
        <Async state={papers} loadingLabel="Reading the new papers" loadingRows={10}>
          {(data) =>
            data.as_of === null ? (
              <EmptyState
                title="No papers yet"
                message="The days on which NASA released them come with the next nightly update."
              />
            ) : (
              <>
                <p className="conflict-headline">{headline(tab, data)}</p>
                <Rows data={data} list={list} />
              </>
            )
          }
        </Async>
      </Panel>

      <Panel title="How to read this">
        <div className="prose">
          <p>
            The day is the one on which the archive released the numbers, which can be long after the
            paper came out. &ldquo;Before&rdquo; is what the latest of the earlier papers says that
            gives the number at all. For its own list NASA&rsquo;s archive picks one paper per planet,
            and that can be another one, so a planet&rsquo;s page may still show an older number first.
          </p>
          <p>
            A new number is not a better one. σ counts how many margins the two are apart: from {SURE}σ
            on, the margins do not explain the step. Limits are left out, and a minimum mass, which is
            what the wobble of a star gives, is only set beside another minimum mass.
          </p>
        </div>
      </Panel>
    </div>
  );
}

function headline(tab: Tab, { changed, first, new: added }: LatestPapers): string {
  if (tab === "changed")
    return changesHeadline({
      changed: changed.length,
      changed_planets: new Set(changed.map((r) => r.candidate_id)).size,
      unexplained: changed.filter((r) => (r.sigma ?? 0) >= SURE).length,
    });
  if (tab === "first")
    return `${plural(first.length, "number of a known planet", "numbers of known planets")} that no paper in the archive gave before, other than as a limit.`;
  return `${plural(added.length, "planet", "planets")} that no paper in the archive confirmed before, each with the numbers of the paper that did.`;
}

function Rows({ data, list }: { data: LatestPapers; list: ReturnType<typeof useListParams<typeof LIST>> }) {
  const { tab, sort } = list.filters;
  const total = data[tab].length;
  const page = <Row,>(rows: Row[]) => rows.slice(list.offset, list.offset + LIST.limit);
  const { as_of: asOf } = data;
  const shown = Math.max(0, Math.min(LIST.limit, total - list.offset));
  return (
    <>
      <div className="listline">
        <p>
          <span className="listline__count" role="status">
            {plural(total, ...TABS[tab].row)}
          </span>{" "}
          in papers released from {fmtDay(data.since, data.since?.slice(0, 4) !== asOf?.slice(0, 4))} to{" "}
          {fmtDay(asOf, true)}
        </p>
        {tab === "changed" && total > 1 ? (
          <label className="check">
            <input
              type="checkbox"
              checked={sort === "largest"}
              onChange={(e) => list.openTab({ sort: e.target.checked ? "largest" : "newest" })}
            />
            Largest step first
          </label>
        ) : null}
      </div>
      {total === 0 ? (
        <EmptyState title="Nothing in this list" message={TABS[tab].none} />
      ) : pastTheEnd(shown, total) ? (
        <EmptyState title="Nothing on this page" message="The list is shorter than that. Go back a page." />
      ) : tab === "changed" ? (
        <ChangedNumbers rows={page(sort === "largest" ? largestFirst(data.changed) : data.changed)} asOf={asOf} />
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
      {total > LIST.limit ? (
        <Pager offset={list.offset} limit={LIST.limit} total={total} shown={shown} onOffset={list.setOffset} />
      ) : null}
    </>
  );
}

function numberColumn(attribute: PaperAttribute, name: string, unit: string): Column<AddedPlanet> {
  return {
    key: attribute,
    header: `${name} (${unit})`,
    label: `${name.toLowerCase()} (${unit})`,
    num: true,
    render: ({ numbers: { [attribute]: number } }) => {
      if (!number) return <span className="dash">—</span>;
      const tag = qualifierTag(number.qualifier);
      return (
        <span title={qualifierTitle(attribute, number.qualifier)}>
          <NumberCell of={number} />
          {tag ? <span className="qual"> {tag}</span> : null}
        </span>
      );
    },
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
      <span className="cell-cite">
        <Cited by={r} />
      </span>
    ),
  },
];
