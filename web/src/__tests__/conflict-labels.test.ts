import { describe, expect, it } from "vitest";
import { CONFLICT_TABS, dramaticCounterpart } from "../lib/conflicts";

describe("the text over each list", () => {
  it("spells out the words that only an astronomer knows", () => {
    const teff = CONFLICT_TABS.find((t) => t.key === "teff")!;
    expect(teff.headline).toContain("effective temperature (Teff)");
    for (const t of CONFLICT_TABS) expect(t.headline + t.more).not.toMatch(/\bHZ\b|deep-link|corpus/);
  });
  it("says in the same words how far apart the values are, and which row comes first", () => {
    for (const t of CONFLICT_TABS.filter((t) => t.unit)) {
      expect(t.headline).toMatch(/^The same .* more than \d+% apart between sources, the widest gap first\.$/);
    }
  });
});

/** A dramatic row pairs a FALSE POSITIVE with a CONFIRMED or a KNOWN PLANET claim, and its badge
    names the one its sources make: TOI 7858.01 is KNOWN PLANET against FALSE POSITIVE, with no
    CONFIRMED claim at all. */
describe("dramaticCounterpart", () => {
  it("names CONFIRMED when a source says so", () => {
    expect(dramaticCounterpart(["CANDIDATE", "CONFIRMED", "FALSE_POSITIVE"])).toBe("CONFIRMED");
  });
  it("names KNOWN PLANET when no source says CONFIRMED", () => {
    expect(dramaticCounterpart(["FALSE_POSITIVE", "KNOWN_PLANET"])).toBe("KNOWN PLANET");
  });
  it("names both when the row carries no dispositions", () => {
    expect(dramaticCounterpart(undefined)).toBe("CONFIRMED or KNOWN PLANET");
  });
});
