// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation, useNavigate, type NavigateFunction } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import papersJson from "../api/fixtures/papers.json";
import stats from "../api/fixtures/stats.json";
import storiesJson from "../api/fixtures/stories.json";
import type { LatestPapers, PapersInShort, Stories } from "../api/types";
import {
  cameOut,
  changesHeadline,
  changeText,
  largestFirst,
  numberLabel,
  solutionsWords,
  unexplainedWords,
} from "../lib/newpapers";
import { fmtMonth } from "../lib/stories";
import { Overview } from "../views/Overview";
import { Papers } from "../views/Papers";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const papers = papersJson as LatestPapers;
const stories = storiesJson as unknown as Stories & { papers: PapersInShort };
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
    const say = (changed: number, changed_planets: number) => changesHeadline({ changed, changed_planets });
    expect(say(70, 48)).toBe("Papers new to NASA's archive moved 70 numbers of 48 planets by 1% or more.");
    expect(say(1, 1)).toBe("Papers new to NASA's archive moved 1 number of 1 planet by 1% or more.");
    expect(say(0, 0)).toBe("No paper that is new in NASA's archive moved a number by 1% or more.");
    const steps = (changed: number, unexplained: number) => unexplainedWords({ changed, unexplained });
    expect([steps(70, 5), steps(70, 1), steps(1, 1), steps(70, 0)]).toEqual([
      "The margins do not explain 5 of these steps",
      "The margins do not explain one of these steps",
      "The margins do not explain this step",
      null,
    ]);
  });

  it("say of a number that its paper gives others", () => {
    expect(solutionsWords({ n: 4, low: 66.74396547, high: 988.44634577 })).toBe("one of 4 solutions, 66.74 to 988.4");
  });

  it("name the month of a paper that is a year older than its entry", () => {
    const month = (published: string, released: string) => cameOut({ published, released });
    expect(month("2021-03", "2026-09-25")).toBe("2021-03");
    expect(month("2025-11", "2026-11-19")).toBe("2025-11");
    expect(month("2025-12", "2026-11-19")).toBeNull();
    expect(month("", "2026-11-19")).toBeNull();
  });

  it("have the year alone of a paper whose month is not known", () => {
    expect([fmtMonth("2008-05"), fmtMonth("2008-05", true), fmtMonth("2008")]).toEqual(["May 2008", "May", "2008"]);
    // it may be of December
    expect(["2009-11-05", "2009-12-05"].map((released) => cameOut({ published: "2008", released }))).toEqual([
      null,
      "2008",
    ]);
  });
});

it("the largest changes come first by the percent that their rows show", () => {
  const rows = [10, -66, 200, 100].map((change_pct) => ({ ...papers.changed[0], change_pct }));
  expect(largestFirst(rows).map((r) => r.change_pct)).toEqual([200, 100, -66, 10]);
  expect(rows.map((r) => r.change_pct)).toEqual([10, -66, 200, 100]); // the list itself keeps its order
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
let go: NavigateFunction;
let answer: LatestPapers;
let landing: Stories;

function Shell() {
  go = useNavigate();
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
  vi.restoreAllMocks();
});

describe("the page of the new papers", () => {
  it("sets each new number beside the one before, over the papers that give them", async () => {
    await open("/papers");
    expect(host.querySelector(".tab.is-active")!.textContent).toBe(`Changed numbers${papers.changed.length}`);
    expect(text(host.querySelector(".listline p"))).toBe(
      `${papers.changed.length} changes in papers released from September 19 to December 17, 2026`,
    );
    const [first] = papers.changed;
    expect(cells()[0]).toEqual([
      "KMT-2019-BLG-0253L bPlanet mass (M⊕)",
      "9.2 +5 −4.1Hwang et al. 2022",
      "7.18 ± 0.4one of 2 solutions, 7.18 to 9.48Bhadra et al. 2026",
      "−22.0%",
      "0.5",
      "Nov 19",
    ]);
    const [planet, before, now] = [...host.querySelectorAll<HTMLAnchorElement>("tbody tr:first-child a")];
    expect(planet.getAttribute("href")).toBe("/target/KMT-2019-BLG-0253L%20b");
    expect([before.href, now.href]).toEqual([first.before.paper_url, first.paper_url]);
  });

  it("has a feed for those who do not want to come by for it", async () => {
    await open("/papers");
    const link = host.querySelector(".panel__head a")!;
    expect([link.textContent, link.getAttribute("href")]).toEqual(["Atom feed", "/papers.xml"]);
  });

  it("gives the month of two papers that go by one name", async () => {
    await open("/papers");
    const row = cells().find(([name]) => name!.startsWith("HD 48948 b"))!;
    expect(row.slice(1, 3)).toEqual(["4.88 ± 0.21Dalal et al. 2024 (Jul)", "5.43 ± 0.3Dalal et al. 2024 (Nov)"]);
  });

  it("gives no month of a paper of which only the year is known", async () => {
    const row = papers.changed.find((r) => r.name === "HD 48948 b")!;
    answer = { ...papers, changed: [{ ...row, before: { ...row.before, published: "2024" } }] };
    await open("/papers");
    expect(cells()[0].slice(1, 3)).toEqual(["4.88 ± 0.21Dalal et al. 2024", "5.43 ± 0.3Dalal et al. 2024 (Nov)"]);
  });

  it("puts the largest steps first on request, and keeps that in the address", async () => {
    await open("/papers");
    await press("Largest change in percent first");
    expect(address).toBe("/papers?sort=largest");
    expect(cells()[0][0]).toContain(largestFirst(papers.changed)[0].name);
    await press("Largest change in percent first");
    expect(address).toBe("/papers");
  });

  it("finds the steps that the margins do not explain, by a box and by the sentence that counts them", async () => {
    await open("/papers");
    const headline = host.querySelector(".conflict-headline")!;
    expect(headline.textContent).toContain("The margins do not explain 5 of these steps.");
    await act(async () => headline.querySelector("a")!.click());
    expect(address).toBe("/papers?sigma=3");
    expect(cells().map((row) => Number(row[4]) >= 3)).toEqual([true, true, true, true, true]);
    expect(count()).toContain("5 of 70 changes in papers");
    await press("Only steps the margins do not explain");
    expect(address).toBe("/papers");
    expect(cells()).toHaveLength(40);
  });

  it("dates an old paper, and a corrected entry by the first day it was seen", async () => {
    const [row] = papers.changed;
    answer = { ...papers, changed: [{ ...row, published: "2021-03", released: "2026-11-01", corrected: true }] };
    await open("/papers");
    expect(cells()[0][5]).toBe("by Nov 1paper of March 2021");
    expect(host.querySelector("tbody td:last-child [title]")!.getAttribute("title")).toContain("corrected this entry");
  });

  it("gives the least that a mass could be beside a planet's first mass", async () => {
    await open("/papers?tab=first");
    const row = cells().find(([name]) => name!.startsWith("HD 65216 b"))!;
    expect(row.slice(0, 2)).toEqual([
      "HD 65216 bPlanet mass (M⊕)",
      "708.8 +310 −240Wallace et al. 2026before, only a minimum: 411.6 ± 20, Wittenmyer et al. 2019",
    ]);
  });

  it("names every paper that brought a new planet", async () => {
    await open("/papers?tab=new&page=3");
    const row = cells().find(([name]) => name === "TOI-789 b")!;
    expect(row[4]).toBe("Pagés Navarrete 2026 and Collier et al. 2026");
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
    // a zero would say that nothing changed
    expect([...host.querySelectorAll(".tab")].map((t) => t.textContent)).toEqual([
      "Changed numbers", "First numbers", "New planets",
    ]);
  });

  it("says so when a list is empty and when a page is past its end", async () => {
    answer = { ...papers, first: [] };
    await open("/papers?tab=first");
    expect(host.textContent).toContain("Every number in the new papers is one that another paper gave before.");
    await act(async () => root.unmount());
    await open("/papers?page=9");
    expect(host.textContent).toContain("Nothing on this page");
    expect(host.textContent).toContain("nothing on this page · 70 total");
    await act(async () => root.unmount());
    // a list of one page has a way back too
    answer = papers;
    await open("/papers?tab=first&page=2");
    expect(host.textContent).toContain("Nothing on this page");
    await press("Prev");
    expect(address).toBe("/papers?tab=first");
  });

  it("keeps the box of a filter that leaves nothing, and does not say why nothing is left", async () => {
    answer = { ...papers, changed: [{ ...papers.changed[0], sigma: null }] }; // without a margin
    await open("/papers?sigma=3");
    expect(host.textContent).toContain("None of the changes is 3σ or more.");
    await press("Only steps the margins do not explain");
    expect(address).toBe("/papers");
    expect(cells()).toHaveLength(1);
    expect(host.textContent).not.toContain("Only steps"); // one row needs no filter
  });

  it("shows new planets of an API that does not know of second papers", async () => {
    answer = { ...papers, new: papers.new.map(({ also: _, ...planet }) => planet) };
    await open("/papers?tab=new");
    expect(cells()).toHaveLength(40);
  });

  /** Under the last of 40 rows the window stood still, and on a phone nothing of the next page was
      on the screen. */
  it("begins a page that is turned to at its first row, unless that is in view", async () => {
    let jumps = 0;
    const bar = document.body.appendChild(document.createElement("div"));
    bar.className = "topbar";
    let top = 46;
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
      return (this === bar ? { top: 0, bottom: 46 } : { top }) as DOMRect;
    });
    Element.prototype.scrollIntoView = function () {
      if (this.matches(".table-wrap")) jumps += 1; // and not the open tab
    };
    await open("/papers");
    await press("Next");
    expect(jumps).toBe(0);
    top = 45; // its first line is half under the top bar
    await press("Prev");
    expect(jumps).toBe(1);
    await press("Next");
    expect(jumps).toBe(2);
    await act(async () => go(-1)); // which leads to where the reader was (useRouteScroll)
    expect(jumps).toBe(2);
    bar.remove();
  });
});

/** "+169 net since Jul 15" stood beside "since July 15, 2026" in August of the next year. */
it("the landing page names the year of a day in the year before, in its shortest words too", async () => {
  const { confirmed, toi_verdicts, toi_verdicts_month, papers: short } = stories;
  const last = { ...confirmed.series[confirmed.series.length - 1], date: "2027-01-14" };
  const more = () => /3 more planets were released on ([^.]*)\./.exec(`${text(host)}`)?.[1];
  landing = { ...stories, confirmed: { ...confirmed, newest_more: 3 } };
  await open("/");
  expect(more()).toMatch(/^[A-Z][a-z]+ \d+$/); // a day of this year
  await act(async () => root.unmount());
  landing = {
    ...stories,
    as_of: "2027-01-14",
    confirmed: { ...confirmed, series: [...confirmed.series.slice(0, -1), last], newest_more: 3 },
    toi_verdicts: { ...toi_verdicts, to_date: "2027-01-14" },
    toi_verdicts_month: { ...toi_verdicts_month, to_date: "2027-01-14" },
    papers: { ...short, as_of: "2027-01-14" },
  };
  await open("/");
  const chart = host.querySelector("svg[aria-label^='Confirmed planets in each']")!.getAttribute("aria-label");
  // under the chart they stand in their order, and each point says its year
  host.querySelectorAll(".story-axis").forEach((tick) => tick.remove());
  const said = `${text(host)} ${chart}`.replace(/\s/g, " ");
  expect(more()).toMatch(/, 2026$/);
  const days = [...said.matchAll(/(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* \d{1,2}(?!\d)(, 2026)?/g)];
  expect(days.length).toBeGreaterThan(30);
  expect([...new Set(days.filter((day) => !day[1]).map(String))].sort()).toEqual(["Jan 14,", "January 14,"]);
});

describe("the landing page's panel of the new papers", () => {
  it("shows the four planets that moved the most, and leads to the lists", async () => {
    await open("/");
    const shown = panel("New papers, new numbers")!;
    expect(shown.querySelector(".story__headline")!.textContent).toBe(
      `${changesHeadline(stories.papers)} ${unexplainedWords(stories.papers)}.`,
    );
    expect(shown.querySelector(".story__headline a")!.getAttribute("href")).toBe("/papers?sigma=3");
    expect(shown.querySelectorAll("tbody tr")).toHaveLength(4);
    const button = shown.querySelector<HTMLAnchorElement>(".story-more")!;
    expect([button.textContent, button.getAttribute("href")]).toEqual(["All 70 changes, and 11 first numbers", "/papers"]);
    const arrivals = [...host.querySelectorAll<HTMLAnchorElement>(".story-more")].find((a) => a.getAttribute("href") === "/papers?tab=new")!;
    expect(text(arrivals)).toBe("All 124 since September 19, with their papers");
  });

  it.each<[string, PapersInShort | undefined]>([
    [
      "before the first nightly brings the days of release",
      { as_of: null, since: null, changed: 0, changed_planets: 0, unexplained: 0, first: 0, new: 0, largest: [] },
    ],
    ["with an API from before it", undefined],
  ])("is not there %s", async (_, none) => {
    landing = { ...stories, papers: none };
    await open("/");
    expect(host.querySelector(".story__headline")).not.toBeNull();
    expect(panel("New papers, new numbers")).toBeUndefined();
    expect(host.querySelector('a[href^="/papers"]')).toBeNull();
  });
});
