import { describe, expect, it } from "vitest";
import type { Assertion } from "../api/types";
import { periodNote, periodNotes } from "../lib/periods";

/** TESS lists HD 106315 c at 1,221.27 days; eleven papers say 21.06. It is 58 times that. */
describe("a catalog's period that is a multiple of the resolved one", () => {
  it("is explained in the catalog's name", () => {
    expect(periodNote("TESS", 1221.27097726164, 21.05704)).toBe(
      "TESS lists 58 times this period: it probably saw too few transits to tell",
    );
    expect(periodNote("TESS", 1134.67239633331, 141.834025)).toMatch(/^TESS lists 8 times this period/);
    expect(periodNote("Kepler", 20, 10)).toBe(
      "Kepler lists twice this period: the same transits can fit both",
    );
  });

  it("works the other way round", () => {
    expect(periodNote("TESS", 5, 10)).toMatch(/^TESS lists half this period: the same transits/);
    expect(periodNote("TESS", 10, 30)).toMatch(/^TESS lists a third of this period/);
    expect(periodNote("Kepler", 1, 7)).toMatch(/^Kepler lists 1\/7 of this period/);
  });

  it("is not seen in a period that is merely longer, the same, or no period", () => {
    for (const [listed, resolved] of [
      [21.06, 21.057], // the same
      [15, 10], // one and a half times
      [82, 10], // 8.2 times
      [406.3, 10], // 40.6 times: within half a percent of nothing
      [610, 10], // 61 times: so far off, any number is near a multiple
      [0, 10],
      [10, 0],
    ]) {
      expect(periodNote("TESS", listed, resolved)).toBeNull();
    }
  });
});

describe("the notes of a planet's period claims", () => {
  const claim = (source: string, value: string, over: Partial<Assertion> = {}) =>
    ({ source, value, source_ref: null, canonical_disposition: null, observed_at: null, ...over }) as Assertion;

  it("has one a catalog, however many tables repeat its number", () => {
    const notes = periodNotes(
      [
        claim("exofop_toi", "80"),
        claim("nea_toi", "80"),
        claim("ps", "80", { source_ref: "ExoFOP" }),
        claim("koi", "20"),
        claim("ps", "10", { source_ref: "Doe et al. 2027" }),
      ],
      10,
    );
    expect(notes.map((n) => n.split(":")[0])).toEqual([
      "TESS lists 8 times this period",
      "Kepler lists twice this period",
    ]);
  });

  it("finds TESS's number where only the Archive's table has it", () => {
    expect(periodNotes([claim("ps", "80", { source_ref: "ExoFOP" })], 10)).toHaveLength(1);
  });

  it("leaves papers, limits and claims set aside alone, and needs a resolved period", () => {
    expect(
      periodNotes(
        [
          claim("ps", "80", { source_ref: "Doe et al. 2027" }),
          claim("koi", "80", { qualifier: "lower_limit" }),
          claim("nea_toi", "80", { set_aside: "superseded_table" }),
        ],
        10,
      ),
    ).toEqual([]);
    expect(periodNotes([claim("koi", "80")], null)).toEqual([]);
  });
});
