import { Fragment } from "react";
import { Link } from "react-router-dom";
import type {
  AddedPlanet,
  ChangedNumber,
  CitedPaper,
  FirstNumber,
  NumberRow,
  PaperNumber,
  PaperRow,
  PapersInShort,
} from "../api/types";
import { marginShown, SURE } from "../lib/margins";
import {
  cameOut,
  changesHeadline,
  changeText,
  numberLabel,
  solutionsWords,
  unexplainedWords,
} from "../lib/newpapers";
import { planetPath } from "../lib/planetLink";
import { fmtDayShort, fmtMonth } from "../lib/stories";
import { Citation } from "./Citation";
import { DataTable, type Column } from "./DataTable";
import { Qualified } from "./Qualified";
import { Sigma } from "./Sigma";

/* What new papers say of the planets, as the page of the new papers, the landing page and a planet's
   own page list it: every number stands over the paper that gives it. */

export function PlanetCell({ row }: { row: PaperRow }) {
  return (
    <Link to={planetPath(row, row.name)} className="mono-hi">
      {row.name}
    </Link>
  );
}

/** A paper; with its month, if it is known, where one beside it goes by the same name. */
export function Cited({ by, beside }: { by: CitedPaper; beside?: CitedPaper }) {
  if (!by.paper) return null;
  const known = beside?.paper === by.paper && by.published.includes("-");
  const month = known ? ` (${fmtMonth(by.published, true)})` : "";
  return <Citation text={by.paper + month} url={by.paper_url} />;
}

/** The papers that brought a new planet: the one whose numbers it has, and any other of that day. */
export function CitedDebut({ planet: { also = [], ...planet } }: { planet: AddedPlanet }) {
  return (
    <>
      <Cited by={planet} beside={also.find((other) => other.paper === planet.paper)} />
      {also.map((other) => (
        <Fragment key={other.paper_url}>
          {" and "}
          <Cited by={other} beside={planet} />
        </Fragment>
      ))}
    </>
  );
}

/** A number and how far off it can be, with a line when its paper gives others as well. */
export function NumberCell({
  of,
  attribute,
}: {
  of: PaperNumber & Partial<Pick<NumberRow, "qualifier">>;
  attribute: NumberRow["attribute"];
}) {
  return (
    <>
      <span className="num">
        <Qualified
          attribute={attribute}
          value={of.value}
          qualifier={of.qualifier}
          margin={marginShown(of.value, [of])}
        />
      </span>
      {of.solutions ? <span className="hint cell-note">{solutionsWords(of.solutions)}</span> : null}
    </>
  );
}

/** What kind of number it is stands in the first cell of its row. */
function CitedNumber({ of, row, beside }: { of: PaperNumber & CitedPaper; row: NumberRow; beside?: CitedPaper }) {
  return (
    <>
      <NumberCell of={{ ...of, qualifier: null }} attribute={row.attribute} />
      <span className="cell-note cell-cite">
        <Cited by={of} beside={beside} />
      </span>
    </>
  );
}

const CORRECTED =
  "NASA's archive has corrected this entry since, which gave it a new day. By this one it was there";

export const releasedColumn = <Row extends PaperRow>(asOf: string | null): Column<Row> => ({
  key: "released",
  header: "Released",
  label: "released",
  num: true,
  render: (r) => {
    const out = cameOut(r);
    return (
      <>
        <span className="num" title={r.corrected ? CORRECTED : undefined}>
          {r.corrected ? "by\u00a0" : null}
          {fmtDayShort(r.released, asOf)}
        </span>
        {out ? <span className="hint cell-note">paper of {fmtMonth(out)}</span> : null}
      </>
    );
  },
});

/** The planet and which of its numbers it is; the number alone on the planet's own page. */
const rowHead = <Row extends NumberRow>(ownPage?: boolean): Column<Row> => ({
  key: "planet",
  header: ownPage ? "Number" : "Planet",
  render: (r) => {
    const number = numberLabel(r.attribute, r.qualifier);
    if (ownPage) return <span className="mono-hi">{number}</span>;
    return (
      <>
        <PlanetCell row={r} />
        <span className="hint cell-note">{number}</span>
      </>
    );
  },
});

const CHANGED: Column<ChangedNumber>[] = [
  {
    key: "before",
    header: "Before",
    label: "before",
    num: true,
    render: (r) => <CitedNumber of={r.before} row={r} beside={r} />,
  },
  {
    key: "now",
    header: "Now",
    label: "now",
    num: true,
    render: (r) => <CitedNumber of={r} row={r} beside={r.before} />,
  },
  {
    key: "change",
    header: "Change",
    label: "change",
    num: true,
    render: (r) => <span className="num">{changeText(r.change_pct)}</span>,
  },
  {
    key: "sigma",
    // the headers are in capitals, and a capital σ is a sum
    header: (
      <>
        Apart (<span className="as-is">σ</span>)
      </>
    ),
    label: "apart (σ)",
    num: true,
    render: (r) =>
      r.sigma === null ? (
        <span className="dash" title="One of the two has no margin">
          —
        </span>
      ) : (
        <Sigma sigma={r.sigma} />
      ),
  },
];

const FIRST: Column<FirstNumber> = {
  key: "first",
  header: "Its first",
  label: "its first",
  num: true,
  render: (r) => (
    <>
      <CitedNumber of={r} row={r} />
      {r.minimum ? (
        <span className="hint cell-note">
          before, only a minimum: <NumberCell of={r.minimum} attribute={r.attribute} />,{" "}
          <span className="cell-cite">
            <Cited by={r.minimum} beside={r} />
          </span>
        </span>
      ) : null}
    </>
  ),
};

/** One number can change twice, in two papers. */
const keyOf = (r: NumberRow) => `${r.candidate_id} ${r.attribute} ${r.released} ${r.paper_url}`;

interface Rows<Row> {
  rows: Row[];
  /** The day of the newest release, whose year goes without saying. */
  asOf: string | null;
  /** On the page of the planet itself, whose name goes without saying too. */
  ownPage?: boolean;
}

export function ChangedNumbers({ rows, asOf, ownPage }: Rows<ChangedNumber>) {
  return (
    <DataTable
      columns={[rowHead<ChangedNumber>(ownPage), ...CHANGED, releasedColumn<ChangedNumber>(asOf)]}
      rows={rows}
      rowKey={keyOf}
      stickyFirst
      phoneBlocks
    />
  );
}

export function FirstNumbers({ rows, asOf, ownPage }: Rows<FirstNumber>) {
  return (
    <DataTable
      columns={[rowHead<FirstNumber>(ownPage), FIRST, releasedColumn<FirstNumber>(asOf)]}
      rows={rows}
      rowKey={keyOf}
      stickyFirst
      phoneBlocks
    />
  );
}

/** What the changes come to, and the way to those that the margins do not explain. */
export function ChangesHeadline({
  of,
}: {
  of: Pick<PapersInShort, "changed" | "changed_planets" | "unexplained">;
}) {
  const unexplained = unexplainedWords(of);
  return (
    <>
      {changesHeadline(of)}
      {unexplained ? (
        <>
          {" "}
          <Link to={`/papers?sigma=${SURE}`}>{unexplained}</Link>.
        </>
      ) : null}
    </>
  );
}
