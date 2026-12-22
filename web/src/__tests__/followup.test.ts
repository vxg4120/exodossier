import { describe, expect, it } from "vitest";
import {
  afterSettingsChange,
  defaultSite,
  fromField,
  skyLine,
  toField,
  type PassState,
} from "../views/FollowUp";
import { cannedForecast, SITES, type PassesResponse } from "../api/twoskies";

const idle: PassState = { loading: false, data: null, error: null, stale: false };
const data = { passes: [], n_found: 0, truncated: false } as unknown as PassesResponse;

/** A setting change under a forecast marks the slot "out of date"; under an error or a run in
    flight it just clears; an idle slot is the same object (no re-render). */
describe("afterSettingsChange", () => {
  it("leaves an idle slot alone", () => {
    expect(afterSettingsChange(idle)).toBe(idle);
  });
  it("marks a forecast on screen as out of date", () => {
    expect(afterSettingsChange({ ...idle, data })).toEqual({ ...idle, stale: true });
  });
  it("clears an error or a run in flight without the out-of-date word", () => {
    expect(afterSettingsChange({ ...idle, error: "x" })).toEqual(idle);
    expect(afterSettingsChange({ ...idle, loading: true })).toEqual(idle);
  });
});

const HD_189733 = { host: "HD 189733", ra_deg: 300.18, dec_deg: 22.71 };
const CNC_55 = { host: "55 Cnc", ra_deg: 133.147, dec_deg: 28.33 };
const TOI_700 = { host: "TOI-700", ra_deg: 97.0957, dec_deg: -65.5785 };
const site = (key: string) => SITES.find((s) => s.key === key)!;
const kitt = site("kitt_peak");
const at = (iso: string) => Date.parse(iso);

describe("the form's defaults", () => {
  it("reads and writes the start field as UTC", () => {
    expect(toField(at("2026-12-23T05:26:00Z"))).toBe("2026-12-23T05:26");
    expect(fromField("2026-12-23T05:26")).toBe(at("2026-12-23T05:26:00Z"));
    expect(fromField("")).toBeNaN();
  });

  it("starts a target at an observatory it rises over", () => {
    expect(defaultSite(CNC_55).key).toBe("kitt_peak");
    expect(defaultSite(TOI_700).key).toBe("paranal");
    // whatever the declination, one of the presets sees it climb well clear of the horizon
    for (let dec_deg = -90; dec_deg <= 90; dec_deg++) {
      const s = defaultSite({ ra_deg: 0, dec_deg });
      expect(90 - Math.abs(s.lat - dec_deg), `declination ${dec_deg}`).toBeGreaterThanOrEqual(30);
    }
  });
});

/** The line under the form before a forecast: is the chosen start any good, and if not, when is
    the next one that is. */
describe("skyLine before a forecast", () => {
  it("confirms a start with the target up in the dark, and offers nothing", () => {
    expect(skyLine(CNC_55, kitt, at("2026-12-23T05:26Z"), 60, null)).toEqual({
      text: "At this start 55 Cnc is 29° up at Kitt Peak and the sky is dark.",
    });
  });

  it("names daylight, twilight and a target that is down, with the next dark window", () => {
    const later = "HD 189733 is next up in the dark on 2026-12-23 from 01:25 UTC.";
    const next = at("2026-12-23T01:25Z");
    expect(skyLine(HD_189733, kitt, at("2026-12-22T21:00Z"), 60, null)).toEqual({
      text: `At this start it is daytime at Kitt Peak: the Sun is 30° up. ${later}`,
      next,
    });
    expect(skyLine(HD_189733, kitt, at("2026-12-23T00:40Z"), 60, null)).toEqual({
      text: `At this start the sky at Kitt Peak is not dark: the Sun is 3° below the horizon. ${later}`,
      next,
    });
    expect(skyLine(HD_189733, kitt, at("2026-12-23T08:00Z"), 60, null)).toEqual({
      text:
        "At this start HD 189733 is below the horizon at Kitt Peak. " +
        "It is next up in the dark on 2026-12-24 from 01:30 UTC.",
      next: at("2026-12-24T01:30Z"),
    });
  });

  it("never rounds a target up to the very height it is short of", () => {
    // 19.8 degrees at this moment, which would round to the 20 it needs
    const { text } = skyLine(HD_189733, kitt, at("2026-12-23T02:42Z"), 60, null);
    expect(text).toContain("is only 19° up at Kitt Peak, and the forecast needs 20°.");
  });

  it("counts from now when the start is the form's own: the evening may come first", () => {
    const start = at("2026-12-23T05:26Z"); // 22:00 at Kitt Peak, three hours after the target set
    const now = at("2026-12-22T18:00Z");
    expect(skyLine(HD_189733, kitt, start, 60, null, now).next).toBe(at("2026-12-23T01:25Z"));
    expect(skyLine(HD_189733, kitt, start, 60, null).next).toBe(at("2026-12-24T01:30Z"));
  });

  it("sends a target that never rises to an observatory where it does", () => {
    expect(skyLine(TOI_700, kitt, at("2026-12-23T05:26Z"), 60, null)).toEqual({
      text: "TOI-700 never climbs above 20° at Kitt Peak. It does at Cerro Paranal.",
      better: site("paranal"),
    });
  });
});

/** ... and after one: what can leave a streak, and what becomes of the rest. */
describe("skyLine after a forecast", () => {
  const run = (datetime: string, over: Partial<PassesResponse> = {}) => {
    const data = cannedForecast({ ra: 300.18, dec: 22.71, datetime, site: "kitt_peak" });
    return skyLine(HD_189733, kitt, at(datetime), 60, { ...data, ...over });
  };
  const NIGHT = "2026-12-23T01:25:00Z";

  it("leads with daylight, whatever crossed", () => {
    expect(run("2026-12-22T21:00:00Z")).toEqual({
      text:
        "It is daytime at Kitt Peak for this whole window: the Sun is 30° up at the start and 23° up " +
        "at the end. Nothing can leave a streak then. " +
        "HD 189733 is next up in the dark on 2026-12-23 from 01:25 UTC.",
      next: at("2026-12-23T01:25Z"),
    });
  });

  it("says when the sky is only bright, or dark for a part of the window", () => {
    // sunset is in this window, its first dark minute is not
    expect(run("2026-12-23T00:10:00Z").text).toMatch(
      /^The sky at Kitt Peak does not get dark in this window: the Sun is 2° up at the start and 9° below the horizon at the end\./,
    );
    const dusk = run("2026-12-23T00:40:00Z", { n_found: 6, n_streaks: 2 });
    expect(dusk.text).toBe(
      "The sky at Kitt Peak is dark for only part of this window, 01:25 to 01:40 UTC. " +
        "2 of the 6 satellites that come within 5° of HD 189733 can leave a streak. " +
        "The other 4 cross in the Earth's shadow or while the sky is bright. " +
        "HD 189733 is next up in the dark on 2026-12-23 from 01:25 UTC.",
    );
    expect(dusk.next).toBe(at("2026-12-23T01:25Z"));
  });

  it("accounts for every satellite in a dark window", () => {
    const said = (n_found: number, n_streaks: number) => run(NIGHT, { n_found, n_streaks });
    const within = "within 5° of HD 189733";
    expect(said(1234, 57).text).toBe(
      `57 of the 1,234 satellites that come ${within} can leave a streak. ` +
        "The other 1,177 cross in the Earth's shadow.",
    );
    expect(said(6, 5).text).toMatch(/The other one crosses in the Earth's shadow\.$/);
    expect(said(6, 6).text).toBe(`All 6 satellites that come ${within} can leave a streak.`);
    expect(said(6, 0).text).toBe(
      `None of the 6 satellites that come ${within} can leave a streak: they cross in the Earth's shadow.`,
    );
    expect(said(1, 1).text).toBe(`The one satellite that comes ${within} can leave a streak.`);
    expect(said(1, 0).text).toBe(
      `The one satellite that comes ${within} cannot leave a streak: it crosses in the Earth's shadow.`,
    );
    expect(said(0, 0).text).toBe(`No satellite comes ${within} while it is up.`);
    // a dark window needs no way out
    expect(said(6, 0).next).toBeUndefined();
  });

  it("reads an answer from before the Sun was in it", () => {
    const old = { n_streaks: undefined, sun_alt_deg: undefined, dark: undefined, dark_parts: undefined };
    expect(run(NIGHT, { ...old, n_found: 63 })).toEqual({
      text: "63 satellites come within 5° of HD 189733 while it is up.",
    });
  });
});
