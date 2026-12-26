import { describe, expect, it } from "vitest";
import type { NewPlanet, Stories } from "../api/types";
import stories from "../api/fixtures/stories.json";
import {
  dispatch,
  moreReleased,
  NO_RADIUS,
  releaseDay,
  shortFacility,
  SIZE_HINT,
  sizesHeadline,
} from "../lib/stories";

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

const planet = (dates: Partial<NewPlanet>): NewPlanet => ({
  pl_name: "TOI-2079 b", host: "TOI-2079", facility: null, radius_re: 1.32, period_days: 1.49,
  first_seen: "2026-12-20", ...dates,
});
/** The dates are printed with a no-break space, which nobody wants to read in a test. */
const plain = (s: string | null) => s?.replace(/\u00a0/g, " ");

describe("the first sentences of the home page", () => {
  const say = (confirmed: object = {}) =>
    dispatch({ ...stories, confirmed: { ...stories.confirmed, ...confirmed } } as unknown as Stories).map(plain);

  it("say since when TESS follow-up has decided so much, unless that day was the last one named", () => {
    const [grown, decided] = say();
    expect(grown).toMatch(/ since July 15, to 6,451, and 76 new planets arrived after October 1\.$/);
    expect(decided).toMatch(/^Since July 15, TESS follow-up confirmed /);
    expect(say({ added_since_month: 0 })[1]).toMatch(/^In the same span, TESS follow-up confirmed /);
    expect(say({ series: [] })[0]).toMatch(/^Since July 15, TESS follow-up confirmed /);
  });
});

describe("shortFacility", () => {
  it("uses the name people know when the archive's own is a whole line", () => {
    expect(shortFacility("Transiting Exoplanet Survey Satellite (TESS)")).toBe("TESS");
    expect(shortFacility("European Space Agency (ESA) Gaia Satellite")).toBe("Gaia");
    expect(shortFacility("W. M. Keck Observatory")).toBe("W. M. Keck Observatory");
  });
});

/** The day beside a new planet is NASA's; the snapshots only say what the kept pulls can. */
describe("the newest planets", () => {
  it("show the day NASA released them, with the year when it is another one", () => {
    const p = planet({ released: "2026-12-17", last_absent: "2026-12-01" });
    expect(plain(releaseDay(p, "2026-12-22"))).toBe("Dec 17");
    expect(plain(releaseDay(p, "2027-01-02"))).toBe("Dec 17, 2026");
  });
  it("show what the snapshots leave open when the day is not known", () => {
    const p = planet({ released: null, last_absent: "2026-12-01" });
    expect(plain(releaseDay(p, "2026-12-22"))).toBe("Dec 1 to Dec 20");
    expect(plain(releaseDay(p, "2027-01-02"))).toBe("Dec 1, 2026 to Dec 20, 2026");
    // an API from before the release dates sends the first snapshot alone
    expect(plain(releaseDay(planet({}), "2026-12-22"))).toBe("by Dec 20");
  });
  it("say how many of the last day are not listed", () => {
    const dated = [planet({ released: "2026-12-17" }), planet({ released: "2026-12-10" })];
    const more = (newest: NewPlanet[], n: number | undefined, asOf = "2026-12-22") => moreReleased(newest, n, asOf);
    const undated = [planet({ released: null, last_absent: "2026-12-01" })];
    expect(plain(more(dated, 1))).toBe("1 more planet was released on December 10.");
    expect(plain(more(undated, 4))).toBe("4 more planets arrived between December 1 and December 20.");
    expect(plain(more(dated, 1, "2027-01-02"))).toBe("1 more planet was released on December 10, 2026.");
    expect(plain(more(undated, 4, "2027-01-02"))).toBe(
      "4 more planets arrived between December 1, 2026 and December 20, 2026.",
    );
    expect(more(dated, 0)).toBeNull();
    expect(more(dated, undefined)).toBeNull(); // an older API
    expect(more([], 3)).toBeNull();
  });
  it("come newest first in the fixture, each released between its two snapshots", () => {
    const days = stories.confirmed.newest.map((p) => p.released);
    expect(days).toEqual([...days].sort().reverse());
    for (const p of stories.confirmed.newest) {
      expect(p.last_absent <= p.released && p.released <= p.first_seen).toBe(true);
    }
  });
});
