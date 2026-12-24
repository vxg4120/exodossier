import { Fragment, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getStats } from "../api/client";
import type { IngestRun } from "../api/types";
import { DASH } from "../lib/format";

/** The archives the record is made from, and the feeds whose age is the archive's. MAST's list of
 *  exposures is read every day; its detector outlines only when there is something new to outline,
 *  so their date says nothing about how fresh the data are. */
const ARCHIVES: { name: string; href: string; feeds: (r: IngestRun) => boolean }[] = [
  {
    name: "NASA Exoplanet Archive",
    href: "https://exoplanetarchive.ipac.caltech.edu/",
    feeds: (r) => r.source === "nea",
  },
  {
    name: "ExoFOP-TESS",
    href: "https://exofop.ipac.caltech.edu/tess/",
    feeds: (r) => r.source === "exofop",
  },
  {
    name: "MAST",
    href: "https://archive.stsci.edu/",
    feeds: (r) => r.source === "mast" && r.endpoint === "roman_exposures",
  },
];

const DAY_MS = 86_400_000;

/** When the data were last refreshed: one date per archive (null when it was never pulled), and one
 *  for all while they are at most a day apart. It is always the oldest pull that counts, or a feed
 *  that fails every night would hide behind the ones that work. */
export function refreshDates(runs: IngestRun[]): { each: (string | null)[]; all: string | null } {
  const each = ARCHIVES.map(
    ({ feeds }) =>
      runs.filter(feeds).flatMap((r) => r.last_ok_at?.slice(0, 10) ?? []).sort()[0] ?? null,
  );
  // without a date the day is NaN, which is not within a day of anything
  const days = each.map((d) => Date.parse(d ?? ""));
  const together = Math.max(...days) - Math.min(...days) <= DAY_MS;
  return { each, all: together ? [...each].sort()[0] : null };
}

/** The plate's edge-notes: every view closes under a double rule with the record's provenance
 *  in one engraved line: the last refresh, the archives the data belongs to (the exoplanet archives
 *  and MAST, then the satellite catalogs that Follow-up reads through Orbital), the correction
 *  channel. A colophon rather than a footer, as on orbital. */
export function Colophon() {
  const [runs, setRuns] = useState<IngestRun[] | null>();

  useEffect(() => {
    let alive = true;
    getStats()
      .then((s) => {
        if (alive) setRuns(s.ingest_runs);
      })
      // the colophon is annotation, never an error surface
      .catch(() => void (alive && setRuns(null)));
    return () => {
      alive = false;
    };
  }, []);

  return <ColophonLine runs={runs} />;
}

/** The line itself. The date is a dash when `runs` are not to be had. While they are on their way it
 *  is as wide as it will be: on a phone it decides where the lines break. */
export function ColophonLine({ runs }: { runs?: IngestRun[] | null }) {
  const { all, each } = runs ? refreshDates(runs) : { all: runs === null ? DASH : "····-··-··", each: [] };
  return (
    <div className="colophon">
      <span>ExoDossier</span>
      {all ? (
        <span>
          refreshed <span className="num">{all}</span>
        </span>
      ) : null}
      <span>
        {all ? "sources:" : "sources, last refreshed:"}{" "}
        {ARCHIVES.map((a, i) => (
          <Fragment key={a.name}>
            {i > 0 ? " · " : null}
            <a href={a.href} target="_blank" rel="noreferrer">
              {a.name}
            </a>
            {all ? null : <span className="num"> {each[i] ?? "not yet"}</span>}
          </Fragment>
        ))}
      </span>
      <span>
        satellites:{" "}
        <a href="https://celestrak.org/" target="_blank" rel="noreferrer">
          CelesTrak
        </a>{" "}
        ·{" "}
        <a href="https://www.space-track.org/" target="_blank" rel="noreferrer">
          Space-Track
        </a>{" "}
        ·{" "}
        <a href="https://planet4589.org/space/gcat/" target="_blank" rel="noreferrer">
          GCAT
        </a>
      </span>
      <span>
        <Link to="/about">about &amp; methodology</Link>
      </span>
      <span>
        corrections:{" "}
        <a href="https://github.com/vxg4120/exodossier/issues" target="_blank" rel="noreferrer">
          open an issue
        </a>
      </span>
    </div>
  );
}
