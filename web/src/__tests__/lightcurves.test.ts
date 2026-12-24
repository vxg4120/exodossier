import { describe, expect, it } from "vitest";
import type { LightcurveRow } from "../api/types";
import { resultNote, tfopwgLabel } from "../views/Lightcurves";

/** The last column keeps the answer key and adds today's disposition when TFOPWG has changed it,
    as for TOI-4307.01, which was PC in ExoFOP's July 15, 2026 list and is CP now. */
describe("tfopwgLabel", () => {
  it("shows both when the disposition changed since the answer key", () => {
    expect(tfopwgLabel({ tfopwg_disp: "PC", tfopwg_disp_now: "CP" })).toEqual(["Candidate", "now confirmed"]);
  });
  it("shows the answer key alone when nothing changed or nothing is known now", () => {
    expect(tfopwgLabel({ tfopwg_disp: "CP", tfopwg_disp_now: "CP" })).toEqual(["Confirmed"]);
    expect(tfopwgLabel({ tfopwg_disp: "PC", tfopwg_disp_now: null })).toEqual(["Candidate"]);
    expect(tfopwgLabel({ tfopwg_disp: "PC" })).toEqual(["Candidate"]);
  });
});

describe("resultNote", () => {
  const row: Parameters<typeof resultNote>[0] = {
    reason: null,
    match: null,
    stratum: "deep_long",
    known_period_days: 73.58,
    single_event: null,
  };
  const dip = { snr: 22.51 } as LightcurveRow["single_event"];

  it("says which harmonic of the catalog period was found", () => {
    // TOI 4314.01: 37.0 d against 73.58 d in the catalog
    expect(resultNote({ ...row, match: 0.5 })).toBe("found at half the catalog period");
    expect(resultNote({ ...row, match: 2 })).toBe("found at twice the catalog period");
    expect(resultNote({ ...row, match: 3 })).toBe("found at three times the catalog period");
    expect(resultNote({ ...row, match: 1 / 3 })).toBe("found at a third of the catalog period");
    expect(resultNote({ ...row, match: 1.5 })).toBe("found at 1.5 times the catalog period");
    expect(resultNote({ ...row, match: 2 / 3 })).toBe("found at two thirds of the catalog period");
    expect(resultNote({ ...row, match: 4 })).toBe("found at 4 times the catalog period");
  });

  it("adds nothing to a match at the catalog period, or to a plain signal", () => {
    expect(resultNote({ ...row, match: 1 })).toBeNull();
    expect(resultNote(row)).toBeNull();
  });

  it("says that one transit was seen only where that is why the period is not known", () => {
    const single = { ...row, stratum: "single_transit", known_period_days: null };
    expect(resultNote(single)).toBe("only one transit was seen");
    // an older API sends ExoFOP's 0 for a period it does not know
    expect(resultNote({ ...single, known_period_days: 0, single_event: dip })).toBe(
      "only one transit was seen; single dip SNR 22.5",
    );
    expect(resultNote({ ...row, known_period_days: null })).toBeNull();
    expect(resultNote({ ...row, stratum: "long_period", single_event: dip })).toBe(
      "single dip SNR 22.5",
    );
  });

  it("prints the API's reason as it is", () => {
    const reason = "strongest signal (SNR 26.5) is at 3.585 d, the period of HR 858 b";
    expect(resultNote({ ...row, reason })).toBe(reason);
  });
});
