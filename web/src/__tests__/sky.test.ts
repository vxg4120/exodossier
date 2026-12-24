import { describe, expect, it } from "vitest";
import reference from "./sky-altitudes.json";
import { cannedForecast, SITES } from "../api/twoskies";
import {
  altitude,
  culmination,
  nextDarkWindow,
  nextEvening,
  solarTime,
  sunAltitude,
} from "../lib/sky";

const site = (key: string) => SITES.find((s) => s.key === key)!;
const at = (iso: string) => Date.parse(iso);
const iso = (ms: number | null) => (ms === null ? null : new Date(ms).toISOString().slice(0, 16));
const DAY = 86_400_000;
const MINUTE = 60_000;
const HD_189733 = { ra_deg: 300.18, dec_deg: 22.71 };
const TOI_700 = { ra_deg: 97.0957, dec_deg: -65.5785 };

/** The form works out each site's night by itself, so its Sun and its targets are held to the
    altitudes the API's are held to (tests/test_passes_geometry.py). */
describe("the sky over an observatory", () => {
  it("has the Sun and the target where astropy puts them", () => {
    for (const r of reference.altitudes) {
      const where = `${r.site} ${r.utc}`;
      const sun = sunAltitude(site(r.site), at(r.utc));
      expect(Math.abs(sun - r.sun_alt_deg), `${where}: the Sun`).toBeLessThan(0.05);
      const target = altitude(r, site(r.site), at(r.utc));
      expect(Math.abs(target - r.target_alt_deg), `${where}: ${r.target}`).toBeLessThan(0.02);
    }
  });

  it("reads the site's own clock off the Sun", () => {
    expect(solarTime(site("kitt_peak"), at("2026-12-22T21:00Z")).toISOString()).toBe(
      "2026-12-22T13:34:00.000Z",
    );
    expect(solarTime(site("siding_spring"), at("2026-12-22T18:00Z")).toISOString()).toBe(
      "2026-12-23T03:56:00.000Z",
    );
  });

  it("starts at 22:00 on that clock, the next one to come", () => {
    const now = at("2026-12-22T18:00Z");
    expect(iso(nextEvening(site("kitt_peak"), now))).toBe("2026-12-23T05:26");
    expect(iso(nextEvening(site("la_palma"), now))).toBe("2026-12-22T23:12");
    // it is already four in the morning at Siding Spring: tonight there is the 23rd
    expect(iso(nextEvening(site("siding_spring"), now))).toBe("2026-12-23T12:04");
    // a moment past it, the next night's
    expect(iso(nextEvening(site("kitt_peak"), at("2026-12-23T05:27Z")))).toBe("2026-12-24T05:26");
  });

  it("finds that hour dark at every preset on every night of the year", () => {
    for (const s of SITES) {
      for (let d = 0; d < 366; d++) {
        const start = nextEvening(s, at("2026-12-22T18:00Z") + d * DAY);
        expect(sunAltitude(s, start), `${s.place} ${iso(start)}`).toBeLessThan(-12);
      }
    }
  });
});

describe("the next dark window", () => {
  /** Whether the forecast would find the target up and the sky dark at that moment. */
  const good = (t: { ra_deg: number; dec_deg: number }, s: (typeof SITES)[number], ms: number) =>
    altitude(t, s, ms) >= 20 && sunAltitude(s, ms) < -12;

  it("is the first one after the moment asked about, and good from end to end", () => {
    const kitt = site("kitt_peak");
    const from = at("2026-12-22T21:00Z"); // HD 189733 is high at Kitt Peak then, and so is the Sun
    const next = nextDarkWindow(HD_189733, kitt, from, 60)!;
    expect([iso(next.from), iso(next.to)]).toEqual(["2026-12-23T01:25", "2026-12-23T02:40"]);
    for (let ms = next.from; ms <= next.to; ms += MINUTE) expect(good(HD_189733, kitt, ms)).toBe(true);
    // the five minutes before it were still twilight, and five minutes later the target is too low
    expect(good(HD_189733, kitt, next.from - 5 * MINUTE)).toBe(false);
    expect(good(HD_189733, kitt, next.to + 5 * MINUTE)).toBe(false);
  });

  it("opens once the target itself is up, not its place of the year 2000", () => {
    // each of these rises into a dark sky there, so its own height is what opens the window
    const from = at("2026-12-22T18:00Z");
    for (const [ra_deg, dec_deg, key] of [
      [133.147, 28.33, "generic_north"],
      [175.546, 26.706, "la_palma"],
      [144.007, -21.661, "sutherland"],
    ] as const) {
      const [star, s] = [{ ra_deg, dec_deg }, site(key)];
      const next = nextDarkWindow(star, s, from, 60)!.from;
      expect(good(star, s, next), `${key} ${iso(next)}`).toBe(true);
      expect(good(star, s, next - 5 * MINUTE)).toBe(false);
    }
  });

  it("starts at once when the sky is good already", () => {
    const start = at("2026-12-23T02:00Z");
    expect(nextDarkWindow(HD_189733, site("kitt_peak"), start, 5)!.from).toBe(start);
  });

  it("is tomorrow's fifty-five minutes and not a whole hour months later", () => {
    // HD 189733 follows the Sun down at La Palma, a few minutes earlier every night
    const palma = site("la_palma");
    const from = at("2026-12-22T23:12Z");
    const next = nextDarkWindow(HD_189733, palma, from, 60)!;
    expect([iso(next.from), iso(next.to)]).toEqual(["2026-12-23T19:20", "2026-12-23T20:15"]);
    // where the night after has the whole hour, half an hour of this one is no answer
    const late = nextDarkWindow(HD_189733, site("kitt_peak"), at("2026-12-23T02:05Z"), 60)!;
    expect(iso(late.from)).toBe("2026-12-24T01:30");
  });

  it("waits out the months in which a target is up by day only", () => {
    // the Sun passes HD 189733 in January; its first dark window at Paranal is weeks later
    const paranal = site("paranal");
    const from = at("2027-01-15T00:00Z");
    const next = nextDarkWindow(HD_189733, paranal, from, 60)!;
    expect(next.from - from).toBeGreaterThan(30 * DAY);
    expect(good(HD_189733, paranal, next.from) && good(HD_189733, paranal, next.to)).toBe(true);
    expect(next.to - next.from).toBeGreaterThanOrEqual(30 * MINUTE);
  });

  it("never comes where the target stays low", () => {
    expect(culmination(TOI_700, site("kitt_peak"))).toBeLessThan(0);
    expect(nextDarkWindow(TOI_700, site("kitt_peak"), at("2026-12-22T18:00Z"), 60)).toBeNull();
  });

  it("offers what there is of a target that is up for less than the window", () => {
    const kitt = site("kitt_peak");
    // culminates at 20.4 degrees: above the limit for about an hour
    const low = { ra_deg: 97, dec_deg: -37.65 };
    const next = nextDarkWindow(low, kitt, at("2026-12-22T18:00Z"), 180)!.from;
    expect(good(low, kitt, next)).toBe(true);
    expect(good(low, kitt, next + 180 * MINUTE)).toBe(false);
  });
});

/** The offline build answers /passes from one canned forecast, moved into the window asked for.
    What it says about the Sun and the target has to be that window's own. */
describe("the canned forecast", () => {
  const ask = (datetime: string, more = {}) =>
    cannedForecast({ ra: 300.18, dec: 22.71, datetime, site: "kitt_peak", ...more });

  it("tells night, twilight and day apart, as the API does", () => {
    const night = ask("2026-12-23T01:25:00Z");
    expect([night.dark, night.target_visible]).toEqual([true, true]);
    expect(night.n_streaks).toBe(night.passes.filter((p) => p.sunlit && p.dark).length);
    expect(night.n_streaks).toBeGreaterThan(0);
    const day = ask("2026-12-22T21:00:00Z");
    expect([day.dark, day.dark_parts, day.n_streaks]).toEqual([false, [], 0]);
    expect(day.sun_alt_deg).toEqual({ start: 30.1, middle: 27.1, end: 23.4 });
    // every satellite in the sky of a daytime site is in sunlight, none in a dark sky
    expect(day.n_found).toBeGreaterThan(0);
    expect(day.n_sunlit).toBe(day.n_found);
    const dusk = ask("2026-12-23T00:40:00Z");
    expect(dusk.dark).toBe(false);
    expect(dusk.dark_parts).toEqual([
      { start_utc: "2026-12-23T01:25:00Z", end_utc: "2026-12-23T01:40:00Z" },
    ]);
  });

  it("lists nothing for a target that is down, and only what the threshold lets in", () => {
    const down = ask("2026-12-23T08:00:00Z");
    expect([down.target_visible, down.n_found, down.passes]).toEqual([false, 0, []]);
    const narrow = ask("2026-12-23T01:25:00Z", { sep_deg: 1 });
    expect(narrow.passes.every((p) => p.closest_sep_deg < 1)).toBe(true);
    expect(narrow.n_found).toBeLessThan(ask("2026-12-23T01:25:00Z").n_found);
  });
});
