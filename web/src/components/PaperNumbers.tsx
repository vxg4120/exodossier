import { Link } from "react-router-dom";
import type { ChangedNumber, CitedPaper, FirstNumber, PaperNumber, PaperRow } from "../api/types";
import { fmtNum } from "../lib/format";
import { marginShown } from "../lib/margins";
import { changeText, numberLabel } from "../lib/newpapers";
import { planetPath } from "../lib/planetLink";
import { fmtMonth, fmtReleased } from "../lib/stories";
import { Citation } from "./Citation";
import { DataTable, type Column } from "./DataTable";
import { Sigma } from "./Sigma";

/* What new papers say of known planets, as the page of the new papers and the landing page list it:
   every number stands over the paper that gives it. */

export function PlanetCell({ row, about }: { row: PaperRow; about?: string }) {
  return (
    <>
      <Link to={planetPath(row, row.name)} className="mono-hi">
        {row.name}
      </Link>
      {about ? <span className="hint cell-note">{about}</span> : null}
    </>
  );
}

/** A paper; with its month where the one it is set beside goes by the same name. */
export function Cited({ by, beside }: { by: CitedPaper; beside?: CitedPaper }) {
  if (!by.paper) return null;
  const month = beside?.paper === by.paper && by.published ? ` (${fmtMonth(by.published, true)})` : "";
  return <Citation text={by.paper + month} url={by.paper_url} />;
}

/** A number and how far off it can be. */
export function NumberCell({ of }: { of: PaperNumber }) {
  const margin = marginShown(of.value, [of]);
  return (
    <span className="num">
      {fmtNum(of.value)} {margin ? <span className="margin">{margin}</span> : null}
    </span>
  );
}

function CitedNumber({ of, beside }: { of: PaperNumber & CitedPaper; beside?: CitedPaper }) {
  return (
    <>
      <NumberCell of={of} />
      <span className="cell-note cell-cite">
        <Cited by={of} beside={beside} />
      </span>
    </>
  );
}

const about = (r: FirstNumber) => numberLabel(r.attribute, r.qualifier);

export const releasedColumn = <Row extends PaperRow>(asOf: string | null): Column<Row> => ({
  key: "released",
  header: "Released",
  label: "released",
  num: true,
  render: (r) => <span className="num">{fmtReleased(r.released, asOf)}</span>,
});

const CHANGED: Column<ChangedNumber>[] = [
  { key: "planet", header: "Planet", render: (r) => <PlanetCell row={r} about={about(r)} /> },
  {
    key: "before",
    header: "Before",
    label: "before",
    num: true,
    render: (r) => <CitedNumber of={r.before} beside={r} />,
  },
  { key: "now", header: "Now", label: "now", num: true, render: (r) => <CitedNumber of={r} beside={r.before} /> },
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
    header: <>Apart (<span className="as-is">σ</span>)</>,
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

const FIRST: Column<FirstNumber>[] = [
  { key: "planet", header: "Planet", render: (r) => <PlanetCell row={r} about={about(r)} /> },
  { key: "now", header: "Its first", num: true, render: (r) => <CitedNumber of={r} /> },
];

/** One number can change twice, in two papers. */
const keyOf = (r: FirstNumber) => `${r.candidate_id} ${r.attribute} ${r.released} ${r.paper_url}`;

/** `asOf`: the day of the newest release, whose year goes without saying. */
export function ChangedNumbers({ rows, asOf }: { rows: ChangedNumber[]; asOf: string | null }) {
  return (
    <DataTable
      columns={[...CHANGED, releasedColumn(asOf)]}
      rows={rows}
      rowKey={keyOf}
      stickyFirst
      phoneBlocks
    />
  );
}

export function FirstNumbers({ rows, asOf }: { rows: FirstNumber[]; asOf: string | null }) {
  return <DataTable columns={[...FIRST, releasedColumn(asOf)]} rows={rows} rowKey={keyOf} stickyFirst />;
}
