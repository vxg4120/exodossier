import { describe, expect, it } from "vitest";
import {
  afterSettingsChange,
  defaultSite,
  farAhead,
  skyLine,
  type PassState,
} from "../views/FollowUp";
import { cannedForecast, SITES, type PassesResponse } from "../api/twoskies";
import { fromField, readQuestion, toField, writeQuestion } from "../lib/forecast";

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

/** The address asks the question that the form holds, so a forecast can be kept and sent. */
describe("the address of a forecast", () => {
  const read = (query: string) => readQuestion(new URLSearchParams(query));

  it("asks what was asked, to the last setting", () => {
    const q = { ...read("ra=97.0957&dec=-65.5785&name=TOI-700&conflict=1"), site: "paranal", start: "2026-12-23T04:40", minutes: 120, within: 2 };
    const address = writeQuestion({ ...q, target: q.target! }).toString();
    expect(address).toBe(
      "ra=97.0957&dec=-65.5785&name=TOI-700&conflict=1&site=paranal&start=2026-12-23T04%3A40&minutes=120&within=2",
    );
    expect(read(address)).toEqual(q);
    expect(q.target).toMatchObject({ ...TOI_700, has_conflict: true });
  });

  it.each([
    "",
    "ra=&dec=",
    "ra=300.18", // half a place in the sky, and Number(null) is 0
    "ra=999&dec=22",
    "ra=300&dec=-91",
    "ra=abc&dec=1",
  ])("has no target in %j", (query) => {
    expect(read(query).target).toBeNull();
  });

  it("falls back to the form's own defaults for what it gets wrong", () => {
    const plain = { site: null, start: null, minutes: 60, within: 5 };
    expect(read("")).toEqual({ target: null, ...plain });
    const impossible = ["2026-02-30T19:30", "2026-12-23T24:00"]; // a browser reads them as the next day
    for (const start of ["yesterday", "2026-13-45T99:99", "2026-12-23", "2026-12-23T04:40:00Z", ...impossible]) {
      expect(read(`site=mars&start=${start}&minutes=61&within=`), start).toMatchObject(plain);
    }
    expect(read("ra=0&dec=0").target).toMatchObject({ ra_deg: 0, dec_deg: 0, host: "Selected candidate" });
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
    const later = "HD 189733 is next up in the dark on 2026-12-23 from 01:25 to 02:40 UTC.";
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
        "It is next up in the dark on 2026-12-24 from 01:30 to 02:35 UTC.",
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

  it("says that a window is over, and offers the next one from today", () => {
    // a forecast of 14 December that was kept, opened on the 22nd
    const now = at("2026-12-22T19:59Z");
    const k2 = { host: "K2-18", ra_deg: 172.560141, dec_deg: 7.5878315 };
    const down = skyLine(k2, kitt, at("2026-12-14T05:26Z"), 60, null, now);
    expect(down.text).toMatch(
      /^This window is over\. At this start K2-18 is below the horizon at Kitt Peak\. It is next up in the dark on 2026-12-23 from /,
    );
    const up = skyLine(CNC_55, kitt, at("2026-12-14T06:30Z"), 60, null, now);
    expect(up.text).toMatch(
      /^This window is over\. At this start 55 Cnc is \d+° up at Kitt Peak and the sky is dark\. 55 Cnc is next up in the dark on 2026-12-23 from /,
    );
    for (const line of [down, up]) expect(line.next).toBeGreaterThan(now);
    // while it lasts it is not over
    expect(skyLine(CNC_55, kitt, at("2026-12-23T05:26Z"), 60, null, at("2026-12-23T06:25Z")).next).toBeUndefined();
  });

  it("sends a target that never rises to an observatory where it does", () => {
    expect(skyLine(TOI_700, kitt, at("2026-12-23T05:26Z"), 60, null)).toEqual({
      text: "TOI-700 never climbs above 20° at Kitt Peak. It does at Cerro Paranal.",
      better: site("paranal"),
    });
  });

  it("goes by where a target stands today, and leaves none without a way out", () => {
    // Kitt Peak sees declination -38.04 at 20 degrees. On this side of the sky the -38 of the
    // year 2000 had become -37.85 by 2026, enough for three quarters of an hour above the limit,
    // from 05:46 by astropy ...
    const now = at("2026-10-10T18:00Z");
    const rises = skyLine({ host: "Low", ra_deg: 0, dec_deg: -38 }, kitt, now, 60, null);
    expect(rises.next).toBe(at("2026-10-11T05:55Z"));
    // ... and on the other side -37.85 had become -38: twenty minutes, too short to plan for
    expect(skyLine({ host: "Low", ra_deg: 180, dec_deg: -37.85 }, kitt, now, 60, null)).toEqual({
      text: "Low never climbs above 20° at Kitt Peak. It does at Cerro Paranal.",
      better: site("paranal"),
    });
  });
});

/** The next dark window of a target can be months away, and one press asks for its forecast. */
describe("farAhead", () => {
  const now = Date.parse("2026-12-22T18:00:00Z");
  it("says what a forecast of a far night is good for", () => {
    expect(farAhead(Date.parse("2027-03-19T09:05:00Z"), now)).toBe(
      "This window is 87 days off, so the forecast shows roughly how many satellites cross, not " +
        "which ones or when. Run it again shortly before.",
    );
  });
  it("says nothing of a night within a week, of one that is over, or without a start", () => {
    for (const start of ["2026-12-22T21:00:00Z", "2026-12-29T22:00:00Z", "2026-06-01T22:00:00Z", ""]) {
      expect(farAhead(Date.parse(start), now)).toBeNull();
    }
    expect(farAhead(Date.parse("2026-12-30T22:00:00Z"), now)).toContain("8 days off");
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
        "HD 189733 is next up in the dark on 2026-12-23 from 01:25 to 02:40 UTC.",
      next: at("2026-12-23T01:25Z"),
    });
  });

  it("says when the sky is only bright, or dark for a part of the window", () => {
    // sunset is in this window, its first dark minute is not
    expect(run("2026-12-23T00:10:00Z").text).toMatch(
      /^The sky at Kitt Peak does not get dark in this window: the Sun is 2° up at the start and 9° below the horizon at the end\. The forecast counts a streak only when the Sun is more than 12° down\. HD/,
    );
    const dusk = run("2026-12-23T00:40:00Z", { n_found: 6, n_streaks: 2 });
    expect(dusk.text).toBe(
      "The sky at Kitt Peak is dark for only part of this window, 01:25 to 01:40 UTC. " +
        "2 of the 6 satellites that come within 5° of HD 189733 can leave a streak. " +
        "The other 4 cross in the Earth's shadow or while the sky is bright. " +
        "HD 189733 is next up in the dark on 2026-12-23 from 01:25 to 02:40 UTC.",
    );
    expect(dusk.next).toBe(at("2026-12-23T01:25Z"));
  });

  it("does not call the window at hand the next one", () => {
    // up for an hour at Kitt Peak, which on this morning is the last hour of the night
    const low = { host: "Low", ra_deg: 0, dec_deg: -37.74 };
    const datetime = "2027-07-27T10:40:00Z";
    const found = cannedForecast({ ra: 0, dec: -37.74, datetime, site: "kitt_peak", window_min: 120 });
    const line = skyLine(low, kitt, at(datetime), 120, found);
    expect(line.text).toMatch(/^The sky at Kitt Peak is dark for only part of this window, 10:40 to /);
    expect(line.text).not.toContain("next up");
    expect(line.next).toBeUndefined();
  });

  it("does not deny a target that the forecast caught just above the limit", () => {
    const low = { host: "Low", ra_deg: 180, dec_deg: -37.85 }; // 20.04 degrees at its highest
    const found = { ...cannedForecast({ ra: 300.18, dec: 22.71, datetime: NIGHT }), n_found: 3 };
    expect(skyLine(low, kitt, at(NIGHT), 60, found).text).toMatch(/^\d of the 3 satellites|^All 3 /);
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
