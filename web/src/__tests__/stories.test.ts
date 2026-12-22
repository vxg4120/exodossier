import { describe, expect, it } from "vitest";
import stories from "../api/fixtures/stories.json";
import { NO_RADIUS, SIZE_HINT, sizesHeadline } from "../lib/stories";

const bins = (counts: Record<string, number>) =>
  ["Earth-size", "Super-Earth", "Sub-Neptune", "Neptune-size", "Giant", NO_RADIUS].map((bin) => ({
    bin,
    count: counts[bin] ?? 0,
  }));

/** The size story speaks only of planets somebody measured; the archive's radius estimates are
    counted apart and never decide the headline. */
describe("sizesHeadline", () => {
  it("names the two fullest bins, then the Earth-size planets", () => {
    const sizes = bins({ "Earth-size": 7, "Super-Earth": 17, "Sub-Neptune": 46, Giant: 55 });
    expect(sizesHeadline(sizes, 125)).toBe(
      "Of the 125 new planets, 55 are giants and 46 are sub-Neptunes; 7 are Earth-size.",
    );
  });
  it("leaves the unmeasured planets out of the ranking and out of the total", () => {
    const sizes = bins({ "Earth-size": 1, "Sub-Neptune": 30, Giant: 20, [NO_RADIUS]: 60 });
    expect(sizesHeadline(sizes, 111)).toBe(
      "Of the 51 new planets with a measured radius, 30 are sub-Neptunes and 20 are giants; one is Earth-size.",
    );
  });
  it("mentions the Earth-size planets once when they lead", () => {
    expect(sizesHeadline(bins({ "Earth-size": 3, Giant: 1 }), 4)).toBe(
      "Of the 4 new planets, 3 are Earth-size and one is a giant.",
    );
  });
  it("says so when nobody measured any of them", () => {
    expect(sizesHeadline(bins({ [NO_RADIUS]: 4 }), 4)).toBe("None of the new planets has a measured radius.");
  });
  it("knows every bin the API serves", () => {
    for (const { bin } of stories.confirmed.sizes) {
      expect(bin === NO_RADIUS || bin in SIZE_HINT).toBe(true);
    }
  });
});
