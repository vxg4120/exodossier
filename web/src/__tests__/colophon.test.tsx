// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { StaticRouter } from "react-router-dom/server";
import type { IngestRun } from "../api/types";
import { Colophon, ColophonLine } from "../components/Colophon";
import stats from "../api/fixtures/stats.json";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let answer: Promise<unknown>;
vi.mock("../api/client", () => ({ getStats: () => answer }));

const TONIGHT = "2026-12-22T07:16:50.747230+00:00";
const FEEDS = [
  "exofop/ctoi_csv", "exofop/toi_csv", "mast/roman_exposures",
  "nea/tap_cumulative", "nea/tap_ps", "nea/tap_pscomppars", "nea/tap_toi",
];

/** The ledger after a night on which every feed was pulled, but for the ones given: the time of
    their last good pull, or null when there never was one. */
function ledger(lastOk: Record<string, string | null> = {}): IngestRun[] {
  return FEEDS.map((feed) => {
    const [source, endpoint] = feed.split("/");
    const failed = feed in lastOk;
    return {
      source, endpoint, status: failed ? "error" : "ok", rows_ingested: failed ? 0 : 9564,
      bytes_downloaded: 1, finished_at: TONIGHT, last_ok_at: failed ? lastOk[feed] : TONIGHT,
      last_ok_rows: 9564,
    };
  });
}

/** What the line reads as, up to the satellite catalogs. */
function line(runs?: IngestRun[] | null): string {
  const html = renderToStaticMarkup(
    <StaticRouter location="/">
      <ColophonLine runs={runs} />
    </StaticRouter>,
  );
  const text = html.replace(/<\/span><span>/g, " | ").replace(/<[^>]*>/g, "");
  return text.slice(0, text.indexOf(" | satellites"));
}

const NAMES = "sources: NASA Exoplanet Archive · ExoFOP-TESS · MAST";

describe("the footer's refresh date", () => {
  it("is one date while the archives keep pace", () => {
    expect(line(ledger())).toBe(`ExoDossier | refreshed 2026-12-22 | ${NAMES}`);
  });

  it("is the older day when an archive missed one night", () => {
    const runs = ledger({ "nea/tap_ps": "2026-12-21T07:16:40.000000+00:00" });
    expect(line(runs)).toBe(`ExoDossier | refreshed 2026-12-21 | ${NAMES}`);
  });

  it("is given per archive when one falls behind, and one feed is enough for that", () => {
    const runs = ledger({ "exofop/toi_csv": "2026-11-20T07:16:03.000000+00:00" });
    expect(line(runs)).toBe(
      "ExoDossier | sources, last refreshed: NASA Exoplanet Archive 2026-12-22 · " +
        "ExoFOP-TESS 2026-11-20 · MAST 2026-12-22",
    );
  });

  it("does not take a failed pull for a refresh", () => {
    const runs = ledger({ "exofop/ctoi_csv": null, "exofop/toi_csv": null });
    expect(line(runs)).toContain("ExoFOP-TESS not yet · MAST 2026-12-22");
  });

  it("does not wait for MAST's outlines, which are read only when there are new ones", () => {
    const old = { ...ledger()[2], endpoint: "roman_footprints", last_ok_at: "2026-10-01T07:20:00+00:00" };
    expect(line([...ledger(), old])).toContain("refreshed 2026-12-22 |");
  });

  it("is a dash when the ledger is not to be had", () => {
    expect(line(null)).toBe(`ExoDossier | refreshed — | ${NAMES}`);
  });

  // on a phone the lines broke elsewhere once the date was known, and the footer moved
  it("keeps its room until it is known, or known not to be had", async () => {
    expect(line()).toBe(`ExoDossier | refreshed ····-··-·· | ${NAMES}`);
    expect(line().length).toBe(line(ledger()).length);
    const host = document.createElement("div");
    const root = createRoot(host);
    let settle: { yes: (s: typeof stats) => void; no: (e: Error) => void };
    for (const [end, said] of [["yes", /^refreshed 2026-\d\d-\d\d$/], ["no", /^refreshed —$/]] as const) {
      answer = new Promise((yes, no) => (settle = { yes, no }));
      await act(async () => root.render(<MemoryRouter key={end}><Colophon /></MemoryRouter>));
      const date = () => host.querySelectorAll(".colophon > span")[1].textContent;
      expect(date()).toBe("refreshed ····-··-··");
      await act(async () => (end === "yes" ? settle.yes(stats) : settle.no(new Error("Failed to fetch"))));
      expect(date()).toMatch(said);
    }
    await act(async () => root.unmount());
  });

  it("has a date in the offline fixture", () => {
    expect(line(stats.ingest_runs)).toMatch(/refreshed 2026-\d\d-\d\d \|/);
  });
});
