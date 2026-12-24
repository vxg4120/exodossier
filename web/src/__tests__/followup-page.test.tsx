// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { Link, MemoryRouter, useLocation, useNavigate } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cannedForecast, type PassesResponse } from "../api/twoskies";
import fixture from "../api/fixtures/twoskies.json";
import { FollowUp, PassesResult } from "../views/FollowUp";

// React warns unless the environment says it runs inside act()
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement;
let root: Root;
/** What the page asked /passes for, in order. */
let asked: Record<string, string>[];

/** The network, answered from the offline data. */
async function fetchStub(url: string) {
  const { pathname, searchParams } = new URL(url, "http://test");
  let body: unknown = fixture.congestion;
  if (pathname.endsWith("/targets")) body = fixture.targets;
  if (pathname.endsWith("/passes")) {
    const q = Object.fromEntries(searchParams);
    asked.push(q);
    body = cannedForecast({
      ra: Number(q.ra),
      dec: Number(q.dec),
      datetime: q.datetime,
      site: q.site,
      window_min: Number(q.window_min),
      sep_deg: Number(q.sep_deg),
    });
  }
  return { ok: true, status: 200, json: async () => body };
}

beforeEach(() => {
  // a browser in Tokyo, on the morning of 22 December in Arizona
  vi.stubEnv("TZ", "Asia/Tokyo");
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-22T18:00:00Z") });
  vi.stubGlobal("fetch", fetchStub);
  asked = [];
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

/** The rail's link to the page, what the address holds, and the browser's Back and Forward. */
let address = "";
let go: (steps: number) => Promise<void>;
function Rail() {
  const navigate = useNavigate();
  address = useLocation().search;
  go = (steps) => act(async () => navigate(steps));
  return <Link to="/followup">Follow-up</Link>;
}
const open = (query = "") =>
  act(async () =>
    root.render(
      <MemoryRouter initialEntries={[`/followup${query}`]}>
        <Rail />
        <FollowUp />
      </MemoryRouter>,
    ),
  );
const field = (id: string) => host.querySelector<HTMLInputElement | HTMLSelectElement>(`#ts-${id}`)!;
const text = (selector: string) => host.querySelector(selector)?.textContent ?? "";
const labelOf = (id: string) => text(`label[for="ts-${id}"]`);
const line = () => text(".ts-sky [role=status]");
const figures = () => [...host.querySelectorAll(".ts-summary__k")].map((k) => k.textContent);

/** Change a field as a visitor does: React hears the browser's own event, not an assignment. */
async function set(id: string, value: string) {
  const el = field(id);
  Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), "value")!.set!.call(el, value);
  await act(async () => {
    el.dispatchEvent(new Event(el.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
  });
}
async function press(name: RegExp) {
  const button = [...host.querySelectorAll("button")].find((b) => name.test(b.textContent ?? ""));
  if (!button) throw new Error(`no button named ${name}`);
  button.focus();
  await act(async () => button.click());
}

const HD_189733 = "?ra=300.18&dec=22.71&name=HD%20189733";

describe("the start field", () => {
  it("is UTC, whatever zone the browser is in", async () => {
    // the zone is in force: read as local time, this start is nine hours earlier
    expect(new Date("2026-12-22T21:00").toISOString()).toBe("2026-12-22T12:00:00.000Z");
    await open(HD_189733);
    expect(labelOf("when")).toBe("Start (UTC)");
    await set("when", "2026-12-22T21:00");
    await press(/Run forecast/);
    expect(asked).toEqual([
      expect.objectContaining({ datetime: "2026-12-22T21:00:00.000Z", site: "kitt_peak" }),
    ]);
  });

  it("can be months ahead, and then the forecast says that it cannot name the satellites", async () => {
    await open(HD_189733);
    await set("when", "2027-06-19T08:00");
    expect(line()).not.toContain("days off");
    await press(/Run forecast/);
    expect(line()).toContain("This window is 179 days off, so the forecast shows roughly how many satellites cross");
    await set("when", "2026-12-24T01:30");
    await press(/Run forecast/);
    expect(line()).not.toContain("days off");
  });

  it("starts at 22:00 on the observatory's own clock and follows it until edited", async () => {
    await open("?ra=133.147&dec=28.33&name=55%20Cnc");
    expect(field("when").value).toBe("2026-12-23T05:26");
    expect(text("#ts-when-note")).toBe("2026-12-22 22:00 solar time");
    expect(field("when").getAttribute("aria-describedby")).toBe("ts-when-note");
    await set("site", "la_palma");
    expect(field("when").value).toBe("2026-12-22T23:12");
    expect(text("#ts-when-note")).toBe("2026-12-22 22:00 solar time");
    await set("when", "2026-12-24T03:00");
    await set("site", "paranal");
    expect(field("when").value).toBe("2026-12-24T03:00");
    expect(text("#ts-when-note")).toBe("2026-12-23 22:18 solar time");
  });

  it("names an empty start beside the field, and asks for nothing", async () => {
    await open(HD_189733);
    await set("when", "");
    expect(line()).toBe("");
    await press(/Run forecast/);
    expect(text("#ts-when-note")).toBe("Enter a start date and time first.");
    expect(document.activeElement).toBe(field("when"));
    expect(asked).toEqual([]);
  });
});

describe("the order of the page", () => {
  const titles = () => [...host.querySelectorAll(".panel__title")].map((t) => t.textContent);

  it("starts with the sky, and with the forecast for a planet handed over", async () => {
    await open();
    expect(titles()).toEqual(["The sky is getting crowded", "Line of sight"]);
    act(() => root.unmount());
    root = createRoot(host);
    await open(HD_189733);
    expect(titles()).toEqual(["Line of sight to HD 189733", "The sky is getting crowded"]);
    // where it came from is the group's name: behind the planet's it did not fit in the field
    expect(text("#ts-target optgroup option")).toBe("HD 189733");
    // the title follows the target that the visitor picks next
    await set("target", "1");
    expect(titles()[0]).toBe(`Line of sight to ${fixture.targets.targets[0].host}`);
  });
});

describe("the caveats", () => {
  const points = () => [...host.querySelectorAll(".ts-caveat li")].map((li) => li.querySelector("strong")!.textContent);

  it("stand written out, and on a phone fold out from their points", async () => {
    await open();
    expect(host.querySelectorAll(".ts-caveat details")).toHaveLength(0);
    const all = points();
    expect(all).toHaveLength(4);

    vi.stubGlobal("matchMedia", () => ({ matches: true, addEventListener() {}, removeEventListener() {} }));
    act(() => root.unmount());
    root = createRoot(host);
    await open();
    expect(points()).toEqual(all);
    const folds = [...host.querySelectorAll<HTMLDetailsElement>(".ts-caveat details")];
    expect(folds.map((d) => d.open)).toEqual([false, false, false, false]);
    expect(folds[1].textContent).toMatch(/^Positions are approximate\.The element sets are refreshed/);
  });
});

describe("the crowded sky", () => {
  it("names the largest operator when no element set is recent enough to count by", async () => {
    vi.stubGlobal("fetch", async (url: string) => {
      const answer = await fetchStub(url);
      if (!url.includes("/congestion")) return answer;
      return { ...answer, json: async () => ({ ...fixture.congestion, leo_objects: 0 }) };
    });
    await open();
    const tile = [...host.querySelectorAll(".stat")].find((t) =>
      t.textContent!.startsWith("Largest operator"),
    );
    expect(tile?.textContent).toMatch(/SpaceX payloads on orbit$/);
  });

  it("draws the last label of its map inside the picture", async () => {
    await open();
    const label = [...host.querySelectorAll(".hm-axis-label")].find((t) => t.textContent === "180")!;
    const width = Number(label.closest("svg")!.getAttribute("width"));
    // three digits of 10px type, centred on the edge of the plot
    expect(width - Number(label.getAttribute("x"))).toBeGreaterThanOrEqual(11);
  });
});

describe("the list of targets", () => {
  it("names a verdict as the rest of the site does, not by the graph's code", async () => {
    const [first, ...rest] = fixture.targets.targets;
    vi.stubGlobal("fetch", async (url: string) => {
      const answer = await fetchStub(url);
      if (!url.includes("/targets")) return answer;
      const targets = [{ ...first, disposition: "KNOWN_PLANET" }, ...rest];
      return { ...answer, json: async () => ({ ...fixture.targets, targets }) };
    });
    await open();
    const options = [...host.querySelectorAll("#ts-target option")].map((o) => o.textContent);
    expect(options[0]).toMatch(/ {2}·  known planet$/);
    expect(options.join()).not.toContain("_");
  });
});

describe("a planet handed over from its dossier", () => {
  it("that has set by 22:00 comes with the hours it is up, one press away", async () => {
    await open(HD_189733);
    expect(line()).toBe(
      "At this start HD 189733 is below the horizon at Kitt Peak. " +
        "It is next up in the dark on 2026-12-23 from 01:25 to 02:40 UTC.",
    );
    await press(/Forecast from 01:25 UTC/);
    expect(asked).toEqual([expect.objectContaining({ datetime: "2026-12-23T01:25:00.000Z" })]);
    expect(field("when").value).toBe("2026-12-23T01:25");
    // the button went with the line it belonged to; the keyboard is on the one that repeats it
    expect(document.activeElement?.textContent).toBe("Run forecast");
    expect(line()).toMatch(/^4 of the 6 satellites that come within 5° of HD 189733 can leave a streak\./);
  });

  it("from the southern sky starts at an observatory that sees it", async () => {
    await open("?ra=97.0957&dec=-65.5785&name=TOI-700");
    expect(field("site").value).toBe("paranal");
    expect(line()).toBe("At this start TOI-700 is 43° up at Cerro Paranal and the sky is dark.");
    await set("site", "kitt_peak");
    expect(line()).toBe("TOI-700 never climbs above 20° at Kitt Peak. It does at Cerro Paranal.");
    await press(/Switch to Cerro Paranal/);
    expect(field("site").value).toBe("paranal");
    expect(document.activeElement).toBe(field("site"));
  });
});

describe("the forecast", () => {
  it("for a daytime start says so first and offers the next dark window", async () => {
    await open(HD_189733);
    await set("when", "2026-12-22T21:00");
    await press(/Run forecast/);
    expect(line()).toMatch(/^It is daytime at Kitt Peak for this whole window: the Sun is 30° up/);
    expect(figures().slice(0, 3)).toEqual([
      "can leave a streak",
      "satellites within 5°",
      "highest in this window",
    ]);
    expect(text(".ts-summary__v")).toBe("0");
    expect(host.querySelectorAll("tbody tr").length).toBe(6);
    expect(text("tbody .ts-streak")).toBe("no, sky bright");
    await press(/Forecast from 01:25 UTC/);
    expect(asked.map((q) => q.datetime)).toEqual([
      "2026-12-22T21:00:00.000Z",
      "2026-12-23T01:25:00.000Z",
    ]);
    expect(text(".ts-summary__v")).toBe("4");
  });

  it("goes when a setting changes, and says it is out of date", async () => {
    await open(HD_189733);
    await press(/Forecast from/);
    await set("sep", "2");
    expect(host.querySelector(".ts-summary")).toBeNull();
    expect(host.textContent).toContain("Forecast out of date");
    expect(line()).toBe("At this start HD 189733 is 36° up at Kitt Peak and the sky is dark.");
  });
});

describe("a forecast in the address", () => {
  const titles = () => [...host.querySelectorAll(".panel__title")].map((t) => t.textContent);

  it("is written there when it runs, and the page stays as it is", async () => {
    await open();
    await set("site", "la_palma");
    await set("window", "120");
    expect(address).toBe(""); // choosing is not asking
    await press(/Run forecast/);
    const [first] = fixture.targets.targets;
    expect(Object.fromEntries(new URLSearchParams(address))).toMatchObject({
      name: first.host,
      ra: String(first.ra_deg),
      site: "la_palma",
      start: field("when").value,
      minutes: "120",
      within: "5",
    });
    expect(titles()).toEqual(["The sky is getting crowded", "Line of sight"]);
    expect(asked).toHaveLength(1);
    expect(host.textContent).toContain("The address of this page now asks for this forecast.");
  });

  it("is run at once for whoever opens it, with every setting", async () => {
    await open("?ra=97.0957&dec=-65.5785&name=TOI-700&site=siding_spring&start=2026-12-24T12:10&minutes=30&within=10");
    expect(asked).toEqual([
      { ra: "97.0957", dec: "-65.5785", datetime: "2026-12-24T12:10:00.000Z", site: "siding_spring", window_min: "30", sep_deg: "10" },
    ]);
    expect(["when", "site", "window", "sep"].map((id) => field(id).value)).toEqual([
      "2026-12-24T12:10",
      "siding_spring",
      "30",
      "10",
    ]);
    expect(titles()[0]).toBe("Line of sight to TOI-700");
    expect(host.querySelector(".ts-summary")).not.toBeNull();
  });

  it("is not run for a planet handed over: the visitor has not asked yet", async () => {
    await open(`${HD_189733}&site=paranal`);
    expect(asked).toEqual([]);
    expect(field("site").value).toBe("paranal");
  });

  it("is over when the page is opened anew", async () => {
    await open(HD_189733);
    await press(/Forecast from/);
    await set("sep", "2");
    await act(async () => host.querySelector("a")!.click());
    expect(address).toBe("");
    expect(titles()).toEqual(["The sky is getting crowded", "Line of sight"]);
    expect([field("sep").value, text("#ts-target optgroup option")]).toEqual([
      "5",
      expect.stringContaining(fixture.targets.targets[0].host),
    ]);
    expect(host.querySelector(".ts-summary")).toBeNull();
  });

  it("is over then as well when the form was opened without a planet", async () => {
    const note = "The address of this page now asks for this forecast.";
    await open();
    await press(/Run forecast/);
    expect(host.textContent).toContain(note);
    await act(async () => host.querySelector("a")!.click());
    expect(address).toBe("");
    expect(host.textContent).not.toContain(note);
    expect(host.textContent).toContain("No forecast yet");
  });

  it("is there again for whoever goes back to it, and forward", async () => {
    await open(HD_189733);
    await set("site", "la_palma");
    await press(/Forecast from/);
    const kept = address;
    await act(async () => host.querySelector("a")!.click());
    await press(/Run forecast/);
    const second = address;
    const shows = () => [titles().find((t) => t!.startsWith("Line")), field("site").value, asked[asked.length - 1].ra];
    const other = shows();

    await go(-1);
    expect(address).toBe(kept);
    expect(shows()).toEqual(["Line of sight to HD 189733", "la_palma", "300.18"]);
    expect(host.querySelector(".ts-summary")).not.toBeNull();
    await go(1);
    expect(address).toBe(second);
    expect(shows().slice(1)).toEqual(other.slice(1));
    expect(asked).toHaveLength(4);
  });

  it("counts the whole night of its start: the target was up before it", async () => {
    // 22:00 at Kitt Peak, when HD 189733 has set
    await open(`${HD_189733}&site=kitt_peak&start=2026-12-23T05:26`);
    expect(line()).toContain("next up in the dark on 2026-12-23 from 01:25 to 02:40 UTC.");
  });

  it("says so when its night is over", async () => {
    await open(`${HD_189733}&site=kitt_peak&start=2026-12-14T01:30`);
    expect(asked).toHaveLength(1); // it is run all the same, for a streak in last week's picture
    expect(line()).toMatch(/^This window is over\. .* HD 189733 is next up in the dark on 2026-12-23 from 01:25 to 02:40 UTC\.$/);
  });
});

describe("PassesResult", () => {
  const night = cannedForecast({
    ra: 300.18,
    dec: 22.71,
    datetime: "2026-12-23T01:25:00Z",
    site: "kitt_peak",
  });
  const render = (over: Partial<PassesResponse>) => {
    const box = document.createElement("div");
    box.innerHTML = renderToStaticMarkup(<PassesResult data={{ ...night, ...over }} />);
    return box;
  };
  const column = (box: Element, name: string) => {
    const i = [...box.querySelectorAll("th")].findIndex((th) => th.textContent === name);
    return [...box.querySelectorAll("tbody tr")].map((tr) => tr.children[i]?.textContent);
  };

  it("lists what can leave a streak first, each part closest first", () => {
    const box = render({});
    expect(column(box, "Streak")).toEqual([
      ...Array<string>(4).fill("possible"),
      ...Array<string>(2).fill("no, in shadow"),
    ]);
    const sep = column(box, "Closest sep").map((s) => parseFloat(s!));
    expect(sep.slice(0, 4)).toEqual([...sep.slice(0, 4)].sort((a, b) => a - b));
    expect(sep[4]).toBeLessThan(sep[3]);
  });

  it("says what a capped list holds", () => {
    const note = (over: Partial<PassesResponse>) =>
      render({ truncated: true, n_found: 744, ...over }).querySelector(".hint")?.textContent;
    expect(note({ n_streaks: 4 })).toBe(
      "Showing 6 of 744 passes: all 4 that can leave a streak, then the closest of the others.",
    );
    expect(note({ n_streaks: 90 })).toBe("Showing the 6 closest of the 90 passes that can leave a streak.");
    expect(note({ n_streaks: 0 })).toBe("Showing the 6 closest of 744 passes.");
  });

  it("says how high a target that stays down gets", () => {
    const down = (target_max_alt_deg: number) =>
      render({ target_visible: false, target_max_alt_deg, passes: [], n_found: 0 }).textContent;
    expect(down(12.4)).toContain(
      "This target gets no higher than 12.4° at Kitt Peak, Arizona (TFOP) during the window. " +
        "The forecast counts passes only while it is above 20°.",
    );
    expect(down(-32.1)).toContain("This target stays below the horizon at Kitt Peak");
  });

  it("shows an older API's answer without words it has no ground for", () => {
    const passes = night.passes.map(({ sunlit: _s, dark: _d, ...p }) => p);
    const box = render({ passes, n_streaks: undefined, n_sunlit: undefined, sun_alt_deg: undefined });
    expect(column(box, "Object")).toHaveLength(passes.length);
    expect(box.textContent).not.toMatch(/streak|shadow/i);
  });
});
