import { useId, useState } from "react";
import { Link } from "react-router-dom";
import { getTargetRoman } from "../api/client";
import type { RomanCoverage, RomanExposure } from "../api/types";
import { useApi } from "../hooks/useApi";
import { DASH, fmtDateTime, fmtInt, fmtNum } from "../lib/format";
import { coverageSentence, mastFileHref, programName } from "../lib/roman";
import { DataTable, Pager, pastTheEnd, type Column } from "./DataTable";
import { Panel } from "./Panel";
import { Async, EmptyState } from "./States";

const FILES_SHOWN = 20;

/** What Roman has of one star: how many public exposures it falls inside, in which filters and
    programs, and on request the files themselves, each linked to its page at MAST. */
export function RomanPanel({
  ident,
  star,
  coverage,
}: {
  ident: string;
  star: string;
  coverage: RomanCoverage;
}) {
  const [open, setOpen] = useState(false);
  const listId = useId();
  return (
    <Panel
      title="Imaged by Roman"
      meta={`${fmtInt(coverage.n_exposures)} public ${coverage.n_exposures === 1 ? "exposure" : "exposures"}`}
    >
      <div className="roman-star">
        <p>{coverageSentence(star, coverage)}</p>
        <p className="hint">
          {coverage.filters.length === 1 ? "Filter" : "Filters"} {coverage.filters.join(", ")} ·{" "}
          {coverage.programs.length === 1 ? "observing program" : "observing programs"}{" "}
          {coverage.programs.map((p) => programName(p.program, p.title)).join("; ")}
        </p>
        <button
          type="button"
          className="btn"
          aria-expanded={open}
          aria-controls={listId}
          onClick={() => setOpen((v) => !v)}
        >
          {open ? "Hide the files" : "List the files"}
        </button>
        <div id={listId}>{open ? <Files ident={ident} /> : null}</div>
        <p className="hint">
          Matched by position: the star lies inside the outline of the detector. Whether it is
          clear, saturated or too faint is for the image to say.{" "}
          <Link to="/roman">More about Roman and this catalog</Link>
        </p>
      </div>
    </Panel>
  );
}

function Files({ ident }: { ident: string }) {
  const [offset, setOffset] = useState(0);
  const page = useApi(() => getTargetRoman(ident, FILES_SHOWN, offset), [ident, offset], {
    keep: true,
    keepKey: ident,
  });
  return (
    <Async state={page} loadingLabel="Reading the file list" loadingRows={6}>
      {(data) => (
        <>
          {data.rows.length === 0 ? (
            <EmptyState
              title={pastTheEnd(data.rows.length, data.total) ? "Nothing on this page" : "No files"}
              message="The list changed since it was counted."
            />
          ) : (
            <DataTable columns={FILE_COLUMNS} rows={data.rows} rowKey={(r) => r.file_set} stickyFirst />
          )}
          <Pager
            offset={offset}
            limit={FILES_SHOWN}
            total={data.total}
            shown={page.loading ? undefined : data.rows.length}
            onOffset={setOffset}
          />
        </>
      )}
    </Async>
  );
}

const FILE_COLUMNS: Column<RomanExposure>[] = [
  {
    key: "file",
    header: "File set at MAST",
    render: (r) => (
      <a href={mastFileHref(r.file_set)} target="_blank" rel="noreferrer noopener" className="mono-hi">
        {r.file_set}
      </a>
    ),
  },
  { key: "taken", header: "Taken (UTC)", num: true, render: (r) => fmtDateTime(r.started_at) },
  { key: "filter", header: "Filter", render: (r) => r.filter },
  { key: "detector", header: "Detector", num: true, render: (r) => r.detector },
  {
    key: "exposure",
    header: "Exposure (s)",
    num: true,
    render: (r) => (r.exposure_s === null ? DASH : fmtNum(r.exposure_s)),
  },
  { key: "program", header: "Program", render: (r) => programName(r.program, r.title) },
];
