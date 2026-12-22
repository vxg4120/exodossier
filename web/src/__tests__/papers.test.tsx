// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import papersJson from "../api/fixtures/papers.json";
import stats from "../api/fixtures/stats.json";
import storiesJson from "../api/fixtures/stories.json";
import type { ChangedNumber, LatestPapers, Stories } from "../api/types";
import { changesHeadline, changeText, largestFirst, numberLabel } from "../lib/newpapers";
import { Overview } from "../views/Overview";
import { Papers } from "../views/Papers";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const papers = papersJson as LatestPapers;
const stories = storiesJson as unknown as Stories;
const NONE: LatestPapers = { as_of: null, since: null, changed: [], first: [], new: [] };

describe("the words of a change", () => {
  it("say how far a number moved, with a sign for either way", () => {
    expect([changeText(-67.5), changeText(41.7), changeText(1183.333), changeText(-1)]).toEqual([
      "−67.5%",
      "+41.7%",
      "+1,183.3%",
      "−1.0%",
    ]);
  });

  it("call a minimum mass one", () => {
    expect(numberLabel("planet_mass_me", null)).toBe("Planet mass (M⊕)");
    expect(numberLabel("planet_mass_me", "msini")).toBe("Minimum mass (M⊕)");
    expect(numberLabel("period_days", null)).toBe("Orbital period (d)");
  });

  it("sum the list up, and say how many steps the margins do not explain", () => {
    const say = (changed: number, changed_planets: number, unexplained: number) =>
      changesHeadline({ changed, changed_planets, unexplained });
    expect(say(71, 49, 5)).toBe(
      "New papers moved 71 numbers of 49 known planets by 1% or more. 5 steps are larger than the margins explain.",
    );
    expect(say(2, 1, 1)).toBe(
      "New papers moved 2 numbers of 1 known planet by 1% or more. One step is larger than the margins explain.",
    );
    expect(say(3, 3, 0)).toBe("New papers moved 3 numbers of 3 known planets by 1% or more.");
    expect(say(0, 0, 0)).toBe("No new paper moved a number of a known planet by 1% or more.");
  });
});

describe("the largest steps first", () => {
  const step = (before: number, value: number) => ({ ...papers.changed[0], value, before: { ...papers.changed[0].before, value: before } });

  it("count a step down to a third like one up to three times", () => {
    const rows: ChangedNumber[] = [step(10, 11), step(15, 5.1), step(5, 15), step(1, 2)];
    expect(largestFirst(rows).map((r) => r.value)).toEqual([15, 5.1, 2, 11]);
    expect(rows.map((r) => r.value)).toEqual([11, 5.1, 15, 2]); // the list itself keeps its order
  });
});

/** The landing page's few lines and the page's lists are two answers of one API. */
it("the example data of the landing page is that of the page in short", () => {
  const { largest, ...counts } = stories.papers;
  expect(counts).toEqual({
    as_of: papers.as_of,
    since: papers.since,
    changed: papers.changed.length,
    changed_planets: new Set(papers.changed.map((r) => r.candidate_id)).size,
    unexplained: papers.changed.filter((r) => (r.sigma ?? 0) >= 3).length,
    first: papers.first.length,
    new: papers.new.length,
  });
  expect(largest[0]).toEqual(largestFirst(papers.changed)[0]);
});

let host: HTMLDivElement;
let root: Root;
let address: string;
let answer: LatestPapers;
let landing: Stories;

function Shell() {
  const at = useLocation();
  address = at.pathname + at.search;
  return (
    <Routes>
      <Route path="/" element={<Overview />} />
      <Route path="/papers" element={<Papers />} />
      <Route path="*" element={null} />
    </Routes>
  );
}
const open = async (at: string) => {
  root = createRoot(host);
  await act(async () => root.render(<MemoryRouter initialEntries={[at]}><Shell /></MemoryRouter>));
};
const press = (text: string) =>
  act(async () => [...host.querySelectorAll<HTMLElement>("button, label")].find((b) => b.textContent!.includes(text))!.click());
/** A day stays on one line: "Dec 17" has a blank that does not break. */
const text = (of: Element | null | undefined) => of?.textContent!.replaceAll("\u00a0", " ");
const cells = () => [...host.querySelectorAll("tbody tr")].map((tr) => [...tr.querySelectorAll("td")].map(text));
const count = () => text(host.querySelector(".listline"));
const panel = (title: string) =>
  [...host.querySelectorAll(".panel")].find((p) => p.querySelector(".panel__title")?.textContent === title);

beforeEach(() => {
  host = document.body.appendChild(document.createElement("div"));
  answer = papers;
  landing = stories;
  vi.stubGlobal("fetch", async (url: string) => {
    const at = new URL(url, "http://exo.test").pathname;
    const found = at === "/api/papers" ? answer : at === "/api/stories" ? landing : at === "/api/stats" ? stats : null;
    return found
      ? new Response(JSON.stringify(found), { headers: { "content-type": "application/json" } })
      : new Response("{}", { status: 404, headers: { "content-type": "application/json" } });
  });
});
afterEach(async () => {
  await act(async () => root?.unmount());
  host.remove();
  vi.unstubAllGlobals();
});

describe("the page of the new papers", () => {
  it("sets each new number beside the one before, over the papers that give them", async () => {
    await open("/papers");
    expect(host.querySelector(".tab.is-active")!.textContent).toBe(`Changed numbers${papers.changed.length}`);
    expect(count()).toBe(`${papers.changed.length} changes in papers released from September 19 to December 17, 2026Largest step first`);
    const [first] = papers.changed;
    expect(cells()[0]).toEqual([
      "KMT-2019-BLG-0253L bPlanet mass (M⊕)",
      "9.2 +5 −4.1Hwang et al. 2022",
      "7.18 ± 0.4Bhadra et al. 2026",
      "−22.0%",
      "0.5",
      "Nov 19",
    ]);
    const [planet, before, now] = [...host.querySelectorAll<HTMLAnchorElement>("tbody tr:first-child a")];
    expect(planet.getAttribute("href")).toBe("/target/KMT-2019-BLG-0253L%20b");
    expect([before.href, now.href]).toEqual([first.before.paper_url, first.paper_url]);
  });

  it("gives the month of two papers that go by one name", async () => {
    await open("/papers");
    const row = cells().find(([name]) => name!.startsWith("HD 48948 b"))!;
    expect(row.slice(1, 3)).toEqual(["4.88 ± 0.21Dalal et al. 2024 (Jul)", "5.43 ± 0.3Dalal et al. 2024 (Nov)"]);
  });

  it("puts the largest steps first on request, and keeps that in the address", async () => {
    await open("/papers");
    await press("Largest step first");
    expect(address).toBe("/papers?sort=largest");
    expect(cells()[0][0]).toContain(largestFirst(papers.changed)[0].name);
    await press("Largest step first");
    expect(address).toBe("/papers");
  });

  it("lists the first numbers and the new planets in tabs of their own", async () => {
    await open("/papers?tab=first");
    expect(count()).toContain(`${papers.first.length} first numbers`);
    expect(cells()).toHaveLength(papers.first.length);
    await press("New planets");
    expect(address).toBe("/papers?tab=new");
    expect(cells()).toHaveLength(40);
    expect(cells()[0]).toEqual(["HD 120056 b", "—", "3,178 ± 320", "324.5 ± 2.5", "Gaia Collaboration et al. 2026", "Dec 17"]);
    // a mass that is only a minimum says so
    expect(cells().find(([name]) => name === "TOI-1699 A c")![2]).toBe("1,761 ± 67 minimum");
    await press("Next");
    expect(address).toBe("/papers?tab=new&page=2");
    expect(cells()[0][0]).toBe(papers.new[40].name);
  });

  /** On a phone theme.css takes the head of the table out of sight, so each cell has its own name;
      a row that is laid out as a grid is a table's row only when it says so. */
  it("names every cell for the phone, and stays a table", async () => {
    await open("/papers");
    const row = host.querySelector("tbody tr")!;
    expect([...row.children].map((td) => (td as HTMLElement).dataset.label ?? null)).toEqual([
      null, "before", "now", "change", "apart (σ)", "released",
    ]);
    const roles = (selector: string) => [...new Set([...host.querySelectorAll(selector)].map((e) => e.getAttribute("role")))];
    expect([roles("table"), roles("thead, tbody"), roles("tr"), roles("th"), roles("td")]).toEqual([
      ["table"], ["rowgroup"], ["row"], ["columnheader"], ["cell"],
    ]);
  });

  it("says that the days come with the next nightly as long as there are none", async () => {
    answer = NONE;
    await open("/papers");
    expect(host.textContent).toContain("No papers yet");
    expect(host.querySelector("table")).toBeNull();
  });

  it("says so when a list is empty and when a page is past its end", async () => {
    answer = { ...papers, first: [] };
    await open("/papers?tab=first");
    expect(host.textContent).toContain("Every number in the new papers is one that another paper gave before.");
    await act(async () => root.unmount());
    await open("/papers?page=9");
    expect(host.textContent).toContain("Nothing on this page");
    expect(host.textContent).toContain("nothing on this page · 71 total");
  });
});

describe("the landing page's panel of the new papers", () => {
  it("shows the four planets that moved the most, and leads to the lists", async () => {
    await open("/");
    const shown = panel("New papers, new numbers")!;
    expect(shown.querySelector(".story__headline")!.textContent).toBe(changesHeadline(stories.papers));
    expect(shown.querySelectorAll("tbody tr")).toHaveLength(4);
    const button = shown.querySelector<HTMLAnchorElement>(".story-more")!;
    expect([button.textContent, button.getAttribute("href")]).toEqual(["All 71 changes, and 9 first numbers", "/papers"]);
    const arrivals = [...host.querySelectorAll<HTMLAnchorElement>(".story-more")].find((a) => a.getAttribute("href") === "/papers?tab=new")!;
    expect(text(arrivals)).toBe("All 124 since September 19, with their papers");
  });

  it("is not there before the first nightly brings the days of release", async () => {
    landing = {
      ...stories,
      papers: { as_of: null, since: null, changed: 0, changed_planets: 0, unexplained: 0, first: 0, new: 0, largest: [] },
    };
    await open("/");
    expect(host.querySelector(".story__headline")).not.toBeNull();
    expect(panel("New papers, new numbers")).toBeUndefined();
    expect(host.querySelector('a[href^="/papers"]')).toBeNull();
  });
});
