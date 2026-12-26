// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation, useNavigate, type NavigateFunction } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Conflicts } from "../views/Conflicts";
import { Lightcurves } from "../views/Lightcurves";
import { Papers } from "../views/Papers";
import { Roman } from "../views/Roman";
import { Search } from "../views/Search";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// Lists of the live site's length, one numbered row at a time.
vi.mock("../api/client", async (original) => {
  const roman = (await import("../api/fixtures/roman.json")).default;
  const never = () => new Promise(() => {});
  const list = async (total: number, limit: number, offset: number, row: (n: number) => object) => ({
    total,
    rows: Array.from({ length: Math.max(0, Math.min(limit, total - offset)) }, (_, i) => row(offset + i + 1)),
  });
  const conflicts: Record<string, number> = { disposition: 3437, radius: 1204, teff: 611 };
  const stars: Record<string, number> = { planets: 1931, microlensing: 58, candidates: 612, all: 7756 };
  return {
    ...(await original<object>()),
    getStats: never,
    getConflicts: (tab: string, limit: number, offset: number) =>
      list(conflicts[tab], limit, offset, (n) => ({ candidate_id: n, target: `planet ${n}` })),
    getLightcurveSummary: never,
    getPapers: never,
    getLightcurveResults: (limit: number, offset: number, cohort: string | null) =>
      list(cohort ? 44 : 58, limit, offset, (n) => ({ target_id: n, candidate_id: n, name: `planet ${n}` })),
    getRoman: async () => roman.summary,
    getRomanSky: never,
    getRomanTargets: (kind: string, limit: number, offset: number) =>
      list(stars[kind], limit, offset, (n) => ({
        host: `star ${n}`,
        exposure_s: null,
        filters: [],
        candidates: [{ candidate_id: n, name: `planet ${n}`, disposition: null }],
      })),
    searchTargets: async (q: string) => ({
      query: q,
      count: 1,
      results: [{ candidate_id: 4728, target: `${q} b`, host: q, tic_id: null, disposition: null }],
    }),
  };
});

let host: HTMLDivElement;
let root: Root;
let go: NavigateFunction;
let address: string;
function Shell() {
  go = useNavigate();
  const at = useLocation();
  address = at.pathname + at.search;
  return (
    <Routes>
      <Route path="/conflicts" element={<Conflicts />} />
      <Route path="/lightcurves" element={<Lightcurves />} />
      <Route path="/papers" element={<Papers />} />
      <Route path="/roman" element={<Roman />} />
      <Route path="/search" element={<Search />} />
      <Route path="/target/:id" element={<p>a planet</p>} />
    </Routes>
  );
}
const open = async (at: string) => {
  root = createRoot(host);
  await act(async () => root.render(<MemoryRouter initialEntries={[at]}><Shell /></MemoryRouter>));
};
/** What a reload does: the document starts over from the address and the history entry it had. */
const reload = async () => {
  await act(async () => root.unmount());
  await open(address);
};
const navigate = (to: string | number) => act(async () => (typeof to === "number" ? go(to) : go(to)));
const press = (text: string) =>
  act(async () => [...host.querySelectorAll("button")].find((b) => b.textContent!.includes(text))!.click());
const range = () => host.querySelector(".pager .num")?.textContent;
const activeTab = () => host.querySelector(".tab.is-active")!.textContent;
/** Follow a link of the list. What it calls the planet, by number or by name, is not looked at. */
const openPlanet = async (link: string) => {
  await act(async () => host.querySelector<HTMLElement>(link)!.click());
  expect(host.textContent).toBe("a planet");
};

beforeEach(() => {
  host = document.createElement("div");
  document.body.append(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

/** Working through a list means opening one planet after another, so the page has to be there
    again after Back, after a reload, and for whoever is sent the link. */
describe("a list's page", () => {
  it.each([
    ["/conflicts", "41–80 of 3,437", "/conflicts?page=2"],
    ["/conflicts?tab=radius", "41–80 of 1,204", "/conflicts?tab=radius&page=2"],
    ["/lightcurves?cohort=gold_planet", "41–44 of 44", "/lightcurves?cohort=gold_planet&page=2"],
    ["/roman?stars=all", "26–50 of 7,756", "/roman?stars=all&page=2"],
  ])("survives Back and a reload on %s", async (at, second, link) => {
    await open(at);
    await press("Next");
    expect([range(), address]).toEqual([second, link]);
    await openPlanet("tbody a");
    await navigate(-1);
    expect(range()).toBe(second);
    await reload();
    expect(range()).toBe(second);
  });

  it("is undone by Back, one page at a time", async () => {
    await open("/conflicts");
    await press("Next");
    await press("Next");
    await navigate(-1);
    expect(range()).toBe("41–80 of 3,437");
  });

  // the first press on Prev leads to rows, not to page 89 of 3
  it("goes back to the last page with rows from a page number far past the end", async () => {
    await open("/roman?stars=microlensing&page=90");
    expect(range()).toBe("nothing on this page · 58 total");
    expect(host.textContent).toContain("Nothing on this page");
    await press("Prev");
    expect(range()).toBe("51–58 of 58");
    expect(address).toBe("/roman?stars=microlensing&page=3");
  });
});

/** Each tab goes back to the page it was left on, as it did when the view kept the pages itself. */
describe("the pages of the tabs", () => {
  it.each([
    ["/conflicts", "Planet radius", "Disposition", ["81–120 of 3,437", "1–40 of 1,204"]],
    ["/roman", "Microlensing", "Planet hosts", ["51–75 of 1,931", "1–25 of 58"]],
  ])("are kept through a tab change and a visit to a planet on %s", async (at, other, first, [third, fresh]) => {
    await open(at);
    await press("Next");
    await press("Next");
    expect(range()).toBe(third);
    await press(other);
    expect(range()).toBe(fresh);
    await openPlanet("tbody a");
    await navigate(-1);
    expect(activeTab()).toBe(other);
    await press(first);
    expect(range()).toBe(third);
    expect(address).toBe(`${at}?page=3`);
  });

  it.each([
    ["/conflicts?tab=nonsense&page=two", "Disposition", "1–40 of 3,437"],
    ["/lightcurves?cohort=gold&page=0", "All targets", "1–40 of 58"],
    ["/roman?stars=STARS&page=-3", "Planet hosts", "1–25 of 1,931"],
  ])("open at the first page of the first tab for %s", async (at, tab, first) => {
    await open(at);
    expect([activeTab(), range()]).toEqual([tab, first]);
  });
});

/** Checking a second hit must not mean typing the search again. */
describe("the search", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());
  const box = () => host.querySelector("input")!;
  const hits = () => [...host.querySelectorAll(".result-row__name")].map((n) => n.textContent);
  const type = (text: string) =>
    act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(box(), text);
      box().dispatchEvent(new Event("input", { bubbles: true }));
    });

  it("survives Back and a reload, and can be linked to", async () => {
    await open("/search");
    await type("trappist");
    await act(async () => void (await vi.advanceTimersByTimeAsync(300)));
    expect([address, hits()]).toEqual(["/search?q=trappist", ["trappist b"]]);
    await openPlanet(".result-row");
    await navigate(-1);
    expect([box().value, hits()]).toEqual(["trappist", ["trappist b"]]);
    await reload();
    expect([box().value, hits()]).toEqual(["trappist", ["trappist b"]]);
  });

  it("starts empty again from the Search link in the rail", async () => {
    await open("/search?q=trappist");
    await navigate("/search");
    expect([box().value, hits()]).toEqual(["", []]);
    expect(host.textContent).toContain("Try an example");
  });
});

/* On a phone the tabs of a list are wider than the screen. jsdom has no layout: here the strip is 390 px
   wide, each of its tabs 150, and over the last 32 lies a fade. */
describe("a list's open tab", () => {
  const sides = () => {
    const { left, right } = host.querySelector(".tab.is-active")!.getBoundingClientRect();
    return [left, right];
  };
  beforeEach(() => {
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
      const tabs = this.closest(".tabs");
      const left = this === tabs || !tabs ? 0 : [...tabs.children].indexOf(this) * 150 - tabs.scrollLeft;
      return { left, right: left + (this === tabs ? 390 : 150) } as DOMRect;
    });
  });
  afterEach(() => vi.restoreAllMocks());

  it.each([
    ["/conflicts?tab=teff", "Host Teff"],
    ["/lightcurves?cohort=discovery", "Discovery"],
    ["/papers?tab=new", "New planets"],
    ["/roman?stars=all", "All"],
  ])("is in sight at %s", async (at, name) => {
    await open(at);
    expect(activeTab()).toContain(name);
    expect(sides()).toEqual([390 - 32 - 150, 390 - 32]);
  });

  it("comes into sight when Back opens it", async () => {
    await open("/conflicts?tab=teff");
    await press("Disposition");
    expect(sides()).toEqual([0, 150]);
    await navigate(-1);
    expect(sides()).toEqual([390 - 32 - 150, 390 - 32]);
  });
});
