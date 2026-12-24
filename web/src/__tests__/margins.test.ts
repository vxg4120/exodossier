import { describe, expect, it } from "vitest";
import targets from "../api/fixtures/targets.json";
import type { Assertion, AttributeGroup, TargetDetail, Tension } from "../api/types";
import { fmtMargin, fmtSigma, marginShown, resolvedMargin, spanOf, SURE, tensionNote, withRoom } from "../lib/margins";
import { valueAxis } from "../lib/papers";

const off = (err_plus: number | null, err_minus: number | null = err_plus) => ({ err_plus, err_minus });

describe("a margin in words", () => {
  it.each([
    [0.11, 0.11, "± 0.11"],
    [0.0651, 0.0649, "± 0.065"], // the same at the two digits it is good for
    [0.255, 0.147, "+0.26 −0.15"],
    [1234, 1190, "± 1,200"],
    [0.0000301, 0.0000301, "± 0.00003"],
    [0.3, null, "+0.3"],
    [null, 0.3, "−0.3"],
    [null, null, null],
    [undefined, undefined, null], // an API from before the margins
  ])("%s and %s", (err_plus, err_minus, words) => {
    expect(fmtMargin({ err_plus, err_minus })).toBe(words);
  });

  it("is left out beside a rounded value that it would say too much of", () => {
    expect(marginShown(21.05619, [off(0.000054)])).toBeNull();
    expect(marginShown(21.05619, [off(0.004)])).toBeNull();
    expect(marginShown(21.05619, [off(0.006)])).toBe("± 0.006");
    expect(marginShown(5780.4, [off(0.4)])).toBeNull();
    expect(marginShown(5780.4, [off(12)])).toBe("± 12");
    // "10,170" is good to the ten, and from 100,000 on every digit is printed
    expect(marginShown(10_168, [off(0.635)])).toBeNull();
    expect(marginShown(10_168, [off(12)])).toBe("± 12");
    expect(marginShown(123_456.7, [off(0.6)])).toBe("± 0.6");
    expect(marginShown(0, [off(0.1)])).toBe("± 0.1");
  });

  it("stands for several claims only where they agree on it", () => {
    expect(marginShown(1.5, [off(0.1), off(0.1)])).toBe("± 0.1");
    expect(marginShown(1.5, [off(0.1), off(0.2)])).toBeNull();
    expect(marginShown(1.5, [off(0.1), off(null)])).toBeNull();
    expect(marginShown(1.5, [])).toBeNull();
  });
});

describe("the margin of the resolved value", () => {
  const group = (resolved: number | null, ...assertions: Partial<Assertion>[]) =>
    ({ attribute: "planet_radius_re", kind: "numeric", resolved, assertions }) as unknown as AttributeGroup;

  it("is that of NASA's composite where this gives the value, else of whoever does", () => {
    const paper = { source: "ps", value: "1.5", ...off(0.2) };
    const composite = { source: "pscomppars", value: "1.50", ...off(0.1) };
    expect(resolvedMargin(group(1.5, paper, composite))).toBe("± 0.1");
    expect(resolvedMargin(group(1.5, paper, { ...composite, value: "1.6" }))).toBe("± 0.2");
    expect(resolvedMargin(group(1.6, paper))).toBeNull();
    expect(resolvedMargin(group(null, paper))).toBeNull();
  });

  it("is not taken from a claim that is set aside, or that says another kind of number", () => {
    const aside = { source: "ps", value: "1.5", set_aside: "superseded_table" as const, ...off(0.2) };
    expect(resolvedMargin(group(1.5, aside))).toBeNull();
    expect(resolvedMargin(group(1.5, { source: "ps", value: "1.5", qualifier: "msini", ...off(0.2) }))).toBeNull();
  });
});

describe("what the margins say of a gap", () => {
  const tension = (sigma: number): Tension => ({
    sigma,
    low: { value: 21.05619, ...off(0.000054), by: "Kokori et al. 2023" },
    high: { value: 1221, ...off(0.4), by: "nea_toi" },
  });

  it("is that they explain it, or that they do not", () => {
    expect(tensionNote(tension(2.9))).toMatch(
      /^Of the values that disagree and have margins, these two fit together least: .* are 2\.9σ apart, which their margins can explain$/,
    );
    expect(tensionNote(tension(SURE))).toMatch(/^The margins do not explain the gap: .* are 3\.0σ apart$/);
    expect(tensionNote(null)).toBeNull();
    expect(tensionNote(undefined)).toBeNull();
  });

  it("quotes each value as its paper does, with both sides of its margin", () => {
    const { low, high } = tension(4.2);
    const quoted = { sigma: 4.2, low: { ...low, value: 0.89, err_plus: 68.9, err_minus: 0.15 }, high: { ...high, ...off(12, null) } };
    expect(tensionNote(quoted)).toBe(
      "The margins do not explain the gap: 0.89\u00a0+69\u00a0−0.15 (Kokori et al. 2023) and " +
        "1,221\u00a0+12 (NASA TOI table) are 4.2σ apart",
    );
  });

  it("names a catalog in words, and a number beyond all doubt as one", () => {
    expect(tensionNote(tension(22_000_000))).toBe(
      "The margins do not explain the gap: 21.06 (Kokori et al. 2023) and 1,221 (NASA TOI table) are more than 100σ apart",
    );
    expect([fmtSigma(5.83), fmtSigma(100), fmtSigma(100.1)]).toEqual(["5.8", "100.0", "> 100"]);
  });

  it("is said for the example planets just where the API flags a disagreement", () => {
    const groups = Object.values(
      (targets as unknown as { targets: Record<string, TargetDetail> }).targets,
    ).flatMap((d) => d.attributes);
    expect(groups.filter((g) => g.tension && !g.conflict)).toEqual([]);
    expect(groups.filter((g) => g.tension).length).toBeGreaterThan(20);
  });
});

describe("the lines in a chart", () => {
  it("take a margin given for one side as meant for both", () => {
    expect(spanOf(off(2, 1), 10)).toEqual([9, 12]);
    expect(spanOf(off(2, null), 10)).toEqual([8, 12]);
    expect(spanOf(off(null, 1), 10)).toEqual([9, 11]);
    expect(spanOf(off(null), 10)).toEqual([10, 10]);
  });

  it("get room on the axis, but not at any price", () => {
    expect(withRoom([0, 10], [])).toEqual([0, 10]);
    expect(withRoom([0, 10], [[2, 8]])).toEqual([0, 10]);
    expect(withRoom([0, 10], [[-1, 12]])).toEqual([-1, 12]);
    // one far longer than the others is cut off ...
    expect(withRoom([0, 10], [[0, 0], [5, 5], [-Infinity, 900]])).toEqual([-3.5, 13.5]);
    // ... and no line is, where they are all about as long
    expect(withRoom([0, 10], [[-20, 20], [-16, 26], [-14, 34]])).toEqual([-20, 34]);
  });

  it("never push the axis of positive numbers below zero", () => {
    const { at, ticks } = valueAxis([1, 5], [[-3, 6]]);
    expect(ticks[0].value).toBeGreaterThanOrEqual(0);
    expect(at(0)).toBeGreaterThanOrEqual(0);
  });
});
