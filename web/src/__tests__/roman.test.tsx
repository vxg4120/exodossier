import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { StaticRouter } from "react-router-dom/server";
import roman from "../api/fixtures/roman.json";
import sky from "../api/fixtures/roman_sky.json";
import targets from "../api/fixtures/targets.json";
import type { RomanField, RomanSummary, TargetDetail } from "../api/types";
import { nearestStar, place, scaleDegrees, stepStar } from "../components/RomanSky";
import {
  coverageSentence,
  dateSpan,
  discoveredLine,
  exposureTime,
  lightYears,
  mastFileHref,
  milestoneWhen,
  overlapSentence,
  programName,
  share,
} from "../lib/roman";
import { RomanPage } from "../views/Roman";
import { TargetCard } from "../views/Target";

const summary = (roman as unknown as { summary: RomanSummary }).summary;
const fields = (sky as unknown as { fields: RomanField[] }).fields;
const details = (targets as unknown as { targets: Record<string, TargetDetail> }).targets;
const NBSP = "\u00a0"; // "October 9" never breaks across a line
const text = (html: string) => html.replaceAll(NBSP, " ").replaceAll("&#x27;", "'");
const page = (s: RomanSummary) =>
  text(
    renderToStaticMarkup(
      <StaticRouter location="/roman">
        <RomanPage s={s} />
      </StaticRouter>,
    ),
  );
const card = (detail: TargetDetail) =>
  text(
    renderToStaticMarkup(
      <StaticRouter location={`/target/${detail.candidate.candidate_id}`}>
        <TargetCard detail={detail} />
      </StaticRouter>,
    ),
  );

describe("the map", () => {
  it("puts north up and east to the left, as the sky is seen", () => {
    expect(place(0, 0, 100, 400)).toEqual([200, 200]);
    const [eastX] = place(50, 0, 100, 400); // x grows to the east
    const [, northY] = place(0, 50, 100, 400);
    expect(eastX).toBe(100);
    expect(northY).toBe(100);
  });

  it("finds the star under the pointer, or none when nothing is near", () => {
    const stars: RomanField["stars"] = [
      ["near", 10, 10, 0],
      ["far", -60, -60, 3],
    ];
    const [x, y] = place(10, 10, 100, 400);
    expect(nearestStar(stars, 100, 400, x + 5, y - 4)).toBe(0);
    expect(nearestStar(stars, 100, 400, 5, 5)).toBeNull();
  });

  it("prefers the imaged star of two at the same place, whichever comes first", () => {
    const pair: RomanField["stars"] = [
      ["waiting", 0, 0, 0],
      ["imaged", 0, 0, 7],
    ];
    expect(nearestStar(pair, 100, 400, 200, 200)).toBe(1);
    expect(nearestStar([pair[1], pair[0]], 100, 400, 200, 200)).toBe(0);
  });

  it("steps to the nearest star in the direction of an arrow key, and stays where none is left", () => {
    const stars: RomanField["stars"] = [
      ["middle", 1, 1, 0],
      ["just west, far north", -5, 40, 0],
      ["west", -20, 0, 0],
      ["south", 3, -30, 0],
    ];
    expect(stepStar(stars, null, "ArrowUp")).toBe(0); // the first press finds the middle
    expect(stepStar(stars, 0, "ArrowRight")).toBe(2); // west is to the right
    expect(stepStar(stars, 0, "ArrowUp")).toBe(1);
    expect(stepStar(stars, 0, "ArrowDown")).toBe(3);
    expect(stepStar(stars, 0, "ArrowLeft")).toBe(0);
    expect(stepStar([], null, "ArrowUp")).toBeNull();
  });

  it("draws a scale bar that fits the panel", () => {
    for (const f of fields) {
      const deg = scaleDegrees(f.half);
      expect(deg * 60).toBeLessThanOrEqual(f.half / 2);
    }
  });

  it("keeps every star of the sample inside its panel", () => {
    for (const f of fields) {
      expect(f.stars.length).toBeGreaterThan(0);
      for (const [, x, y] of f.stars) {
        expect(Math.abs(x)).toBeLessThanOrEqual(f.half);
        expect(Math.abs(y)).toBeLessThanOrEqual(f.half);
      }
      expect(f.stars.filter(([, , , n]) => n > 0)).toHaveLength(f.imaged);
    }
  });
});

describe("Roman wording", () => {
  it("prints a span of days with the year once, twice when it changes, or a single day", () => {
    const span = (a: string, b: string) => text(dateSpan(a, b));
    expect(span("2026-09-15T01:07:31Z", "2026-12-20T10:46:42Z")).toBe("September 15 to December 20, 2026");
    expect(span("2026-12-20", "2027-01-03")).toBe("December 20, 2026 to January 3, 2027");
    expect(span("2026-10-09T01:00:00Z", "2026-10-09T23:00:00Z")).toBe("October 9, 2026");
  });

  it("gives an exposure in the unit a reader can picture", () => {
    expect(exposureTime(54.2)).toBe("54 seconds");
    expect(exposureTime(720)).toBe("12 minutes");
    expect(exposureTime(78786.6)).toBe("21.9 hours");
  });

  it("dates a milestone by its day or its season", () => {
    const m = { done: false, overdue: false, source: "", title: "" };
    expect(text(milestoneWhen({ ...m, start: "2027-01-01", end: null }))).toBe("January 1, 2027");
    expect(text(milestoneWhen({ ...m, start: "2027-02-12", end: "2027-04-24" }))).toBe(
      "February 12 to April 24, 2027",
    );
  });

  it("never rounds a small share to nothing", () => {
    expect(share(7756, 17512)).toBe("44%");
    expect(share(58, 17512)).toBe("0.3%");
    expect(share(0, 17512)).toBe("0%");
    expect(share(0, 0)).toBe("0%");
  });

  it("names a program with the ID the mission asks to be cited by", () => {
    expect(programName(1007, "WFI Bandpass Uniformity")).toBe("WFI Bandpass Uniformity, ID 1007");
    expect(programName(1007, null)).toBe("ID 1007");
  });

  it("says how a planet was found from whatever is on record", () => {
    expect(discoveredLine({ facility: "OGLE", year: 2005, method: "Microlensing" })).toBe(
      "Discovered in 2005 by microlensing, credited to OGLE",
    );
    expect(
      discoveredLine({ facility: "Multiple Observatories", year: 2017, method: "Transit" }),
    ).toBe("Discovered in 2017 by transit, credited to several observatories");
    expect(discoveredLine({ facility: "Kepler", year: null, method: null })).toBe(
      "Discovery credited to Kepler",
    );
    expect(discoveredLine({ facility: null, year: 2005, method: null })).toBe("Discovered in 2005");
    expect(discoveredLine({ facility: null, year: null, method: null })).toBeNull();
    expect(discoveredLine(null)).toBeNull();
    expect(discoveredLine(undefined)).toBeNull();
  });

  it("turns parsecs into light-years at three figures", () => {
    expect(lightYears(12.5855)).toBe("41 light-years");
    expect(lightYears(552)).toBe("1,800 light-years");
    expect(lightYears(6600)).toBe("21,500 light-years");
  });

  it("links a file set by the one form MAST opens", () => {
    expect(mastFileHref("r0104306004001009001_0004_wfi02_f213")).toBe(
      "https://mast.stsci.edu/search/ui/#/roman_wfi/results?dataset_id=r0104306004001009001_0004_wfi02_f213&useStore=false",
    );
  });
});

describe("the page", () => {
  it("opens with the overlap and counts no planet found by Roman while there is none", () => {
    const html = page(summary);
    expect(html).toContain(overlapSentence(summary));
    expect(html).toContain(summary.coverage.stars_imaged.toLocaleString("en-US"));
    expect(html).toContain("none in the NASA Exoplanet Archive yet");
    expect(html).not.toContain("Planets Roman has found");
  });

  it("does not call the microlensing planets none before they are counted", () => {
    const survey = (over: Partial<RomanSummary>) => {
      const text = page({ ...summary, ...over }).replace(/<[^>]*>/g, "");
      return text.slice(text.indexOf("only as an estimate."), text.indexOf(" is also expected"));
    };
    expect(survey({})).toBe(
      "only as an estimate.This catalog holds 296 planets found by microlensing so far, and 58 of " +
        "them already lie inside a public Roman image. The survey",
    );
    const none = { total: 0, first_at: null, last_at: null };
    expect(survey({ exposures: none })).toBe(
      "only as an estimate.This catalog holds 296 planets found by microlensing so far. The survey",
    );
    // the evening of the update, before the first rebuild has read how each planet was found
    const coverage = { ...summary.coverage, microlensing: 0, microlensing_imaged: 0 };
    expect(survey({ exposures: none, coverage })).toBe("only as an estimate.The survey");
  });

  it("lists Roman's planets as soon as the Archive credits one", () => {
    const first = { name: "ROMAN-2027-BLG-0001L b", method: "Microlensing", year: 2027 };
    const html = page({ ...summary, discoveries: [first] });
    expect(html).toContain("Planets Roman has found");
    expect(html).toContain('href="/target/ROMAN-2027-BLG-0001L%20b"');
    expect(html).toContain("Microlensing, 2027");
    expect(html).not.toContain("none in the NASA Exoplanet Archive yet");
  });

  it("lists Roman's planets even while there is no list of its images", () => {
    const first = { name: "ROMAN-2027-BLG-0001L b", method: "Microlensing", year: 2027 };
    const html = page({
      ...summary,
      exposures: { total: 0, first_at: null, last_at: null },
      programs: [],
      discoveries: [first],
    });
    expect(html).toContain("No Roman images on file yet");
    expect(html).toContain('href="/target/ROMAN-2027-BLG-0001L%20b"');
  });

  it("links the spacecraft to the sister site the server names, or leaves it out", () => {
    expect(page({ ...summary, spacecraft_url: "https://orbit.example/resolver/1" })).toContain(
      'href="https://orbit.example/resolver/1"',
    );
    expect(page({ ...summary, spacecraft_url: undefined })).not.toContain("The spacecraft itself");
  });

  it("marks only the dates still ahead as planned, and links each to its source", () => {
    const html = page(summary);
    expect(html.match(/ planned</g)).toHaveLength(summary.milestones.filter((m) => !m.done).length);
    for (const m of summary.milestones) expect(html).toContain(`href="${m.source}"`);
    expect(html).not.toContain("not yet checked here");
  });

  it("says of a planned day that has passed that nobody has checked it", () => {
    const [first, ...rest] = summary.milestones.filter((m) => !m.done);
    const html = page({ ...summary, milestones: [{ ...first!, overdue: true }, ...rest] });
    expect(html.match(/ planned, not yet checked here</g)).toHaveLength(1);
  });

  it("says so when no list of images has arrived yet, and still explains the rest", () => {
    const html = page({
      ...summary,
      checked_at: null,
      exposures: { total: 0, first_at: null, last_at: null },
      coverage: { ...summary.coverage, stars_imaged: 0, hosts_imaged: 0, planets_imaged: 0 },
      programs: [],
    });
    expect(html).toContain("No Roman images on file yet");
    expect(html).toContain("What happens when");
    expect(html).not.toContain("Stars Roman has imaged");
    expect(html).not.toContain("The programs behind these images");
  });
});

describe("a planet's page", () => {
  const imaged = Object.values(details).find((d) => d.roman)!;
  const notImaged = Object.values(details).find((d) => !d.roman && d.discovery)!;

  it("says what Roman has of its star, and nothing when it has nothing", () => {
    const html = card(imaged);
    expect(html).toContain("Imaged by Roman");
    expect(html).toContain(text(coverageSentence(imaged.star.name!, imaged.roman!)));
    expect(card(notImaged)).not.toContain("Imaged by Roman");
  });

  it("speaks of one exposure in the singular", () => {
    const one = coverageSentence("Kepler-404", { ...imaged.roman!, n_exposures: 1 });
    expect(one).toContain("falls inside one public exposure by");
  });

  it("names the discovery, the distance and what kind of number each figure is", () => {
    const html = card(details["12323"]); // 55 Cnc b: radius estimated from the mass
    expect(html).toContain("Discovered in 1996 by radial velocity, credited to Lick Observatory");
    expect(html).toContain("41 light-years");
    expect(html).toContain('13.9<span class="qual"> estimate</span>');
    const limited = card(details["7746"]); // TOI-1836 c: only an upper limit on the mass
    expect(limited).toContain("&lt; 8");
  });

  it("leaves out the figures nobody gives, and still renders an answer without the new fields", () => {
    const { candidate, star, ...rest } = details["12323"];
    const old = {
      ...rest,
      candidate: { ...candidate, planet_mass_me: undefined, semi_major_axis_au: undefined, qualifiers: undefined },
      star: { ...star, mstar_msun: undefined, distance_pc: undefined, qualifiers: undefined },
      discovery: undefined,
      roman: undefined,
    } as TargetDetail;
    const html = card(old);
    expect(html).not.toContain("Mass (M⊕)");
    expect(html).not.toContain("Distance (pc)");
    expect(html).not.toContain("Discovered");
    expect(html).toContain("13.9");
  });
});
