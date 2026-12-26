// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation, useNavigate, type NavigateFunction } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import period from "../api/fixtures/conflicts_period.json";
import verdicts from "../api/fixtures/conflicts_disposition.json";
import stats from "../api/fixtures/stats.json";
import stories from "../api/fixtures/stories.json";
import { Conflicts } from "../views/Conflicts";
import { Overview } from "../views/Overview";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

type Answer = { rows: object[]; total: number; unfiltered_total?: number; as_of?: string };

let host: HTMLDivElement;
let root: Root;
let go: NavigateFunction;
let address: string;
/** What the page asked the API for its rows, and what the API answers. */
let asked: string[];
const lastAsked = () => asked[asked.length - 1];
let answer: (query: URLSearchParams) => Answer;
/** While it is set, a list waits for it. */
let held: Promise<void> | undefined;
let counts: typeof stats;
let told: object;

function Shell() {
  go = useNavigate();
  const at = useLocation();
  address = at.pathname + at.search;
  return (
    <Routes>
      <Route path="/" element={<Overview />} />
      <Route path="/conflicts" element={<Conflicts />} />
      <Route path="*" element={null} />
    </Routes>
  );
}
const open = async (at: string) => {
  root = createRoot(host);
  await act(async () => root.render(<MemoryRouter initialEntries={[at]}><Shell /></MemoryRouter>));
};
const navigate = (to: string | number) => act(async () => (typeof to === "number" ? go(to) : go(to)));
const press = (text: string) =>
  act(async () => [...host.querySelectorAll("button")].find((b) => b.textContent!.includes(text))!.click());
const field = () => host.querySelector<HTMLInputElement>('input[type="search"]')!;
const only = () => host.querySelector<HTMLInputElement>('input[type="checkbox"]');
const count = () => host.querySelector(".listline__count")?.textContent;
const file = () => [...host.querySelectorAll("a")].find((a) => a.textContent!.startsWith("Download"));
/** Type into the filter and wait for the pause that sends it. */
const type = async (text: string) => {
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(field(), text);
    field().dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => void (await vi.advanceTimersByTimeAsync(300)));
};
const row = (planet: string) =>
  [...host.querySelectorAll("tbody tr")]
    .map((tr) => [...tr.querySelectorAll("td")].map((td) => td.textContent))
    .find(([name]) => name!.startsWith(planet))!;

beforeEach(() => {
  vi.useFakeTimers();
  host = document.body.appendChild(document.createElement("div"));
  asked = [];
  held = undefined;
  counts = stats;
  told = stories;
  // a list of 197, of which the filters leave three
  answer = (query) => {
    const filtered = ["q", "dramatic", "min_sigma"].some((name) => query.has(name));
    return {
      rows: verdicts.rows.slice(0, filtered ? 3 : 40),
      total: filtered ? 3 : 197,
      unfiltered_total: 197,
      as_of: "2026-12-22",
    };
  };
  vi.stubGlobal("fetch", async (url: string) => {
    const at = new URL(url, "http://exo.test");
    if (at.pathname === "/api/conflicts") {
      asked.push(at.search);
      await held;
    }
    const answers: Record<string, unknown> = { "/api/stats": counts, "/api/stories": told };
    return {
      ok: true,
      status: 200,
      json: async () => answers[at.pathname] ?? answer(at.searchParams),
    };
  });
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("the text over a list", () => {
  const over = () => host.querySelector(".conflict-headline")!;

  it("stands written out, and on a phone folds out from its first sentence, for every list anew", async () => {
    await open("/conflicts?tab=radius");
    // both are there, and the style sheet shows one of them
    const all = over().querySelector(".fold-out")!.textContent;
    expect(all).toMatch(/the widest gap first\. At the top are fits that went wrong/);
    const fold = () => over().querySelector<HTMLDetailsElement>("details.fold-in")!;
    expect(fold().open).toBe(false);
    expect(fold().querySelector("summary")!.textContent).toMatch(/^The same planet, .* the widest gap first\.$/);
    expect(fold().textContent!.replace("first.At", "first. At")).toBe(all);
    fold().open = true;
    await press("Period");
    expect(fold().open).toBe(false);
  });
});

describe("the filters of a conflict list", () => {
  it("find a planet, from the first page on, and live in the address", async () => {
    await open("/conflicts?page=3");
    expect(count()).toBe("197 candidates");
    await type("toi-1836 ");
    expect(address).toBe("/conflicts?q=toi-1836+");
    expect(lastAsked()).toBe("?type=disposition&q=toi-1836&limit=40&offset=0");
    expect(count()).toBe("3 of 197 candidates");
    // whoever is sent the link gets the same rows, and the field says why there are so few
    await act(async () => root.unmount());
    await open(address);
    expect([field().value, count()]).toEqual(["toi-1836 ", "3 of 197 candidates"]);
  });

  it("keep the false positives that another catalog confirms, and Back takes the switch back", async () => {
    await open("/conflicts?page=2");
    await act(async () => only()!.click());
    expect(address).toBe("/conflicts?dramatic=true");
    expect(lastAsked()).toBe("?type=disposition&dramatic=true&limit=40&offset=0");
    expect([only()!.checked, count()]).toEqual([true, "3 of 197 candidates"]);
    await navigate(-1);
    expect([address, only()!.checked]).toEqual(["/conflicts?page=2", false]);
  });

  it("go along to another list, except the switch of the verdicts, which only they have", async () => {
    await open("/conflicts?dramatic=true&q=kepler");
    await press("Planet radius");
    expect(address).toBe("/conflicts?tab=radius&q=kepler");
    expect(only()!.checked).toBe(false);
    // the API refuses it for the other lists, so an address that asks for both must not pass it on
    await navigate("/conflicts?tab=radius&dramatic=true");
    expect(lastAsked()).toBe("?type=radius&limit=40&offset=0");
    expect(count()).toBe("197 planets");
  });

  it("keep the gaps that the margins do not explain, in every list of numbers and not among the verdicts", async () => {
    await open("/conflicts?tab=radius&page=2");
    expect(only()!.parentElement!.textContent).toBe("Only gaps the margins do not explain (3σ or more)");
    await act(async () => only()!.click());
    expect(address).toBe("/conflicts?tab=radius&sigma=3");
    expect(lastAsked()).toBe("?type=radius&min_sigma=3&limit=40&offset=0");
    expect([only()!.checked, count()]).toEqual([true, "3 of 197 planets"]);
    expect(file()!.getAttribute("href")).toBe("/api/conflicts.csv?type=radius&min_sigma=3");

    await press("Host Teff");
    expect(address).toBe("/conflicts?tab=teff&sigma=3");
    await press("Disposition");
    expect([address, only()!.checked]).toEqual(["/conflicts", false]);
    await navigate("/conflicts?sigma=3");
    expect(lastAsked()).toBe("?type=disposition&limit=40&offset=0");

    await navigate("/conflicts?tab=radius&sigma=2"); // not a number that the page offers
    expect(lastAsked()).toBe("?type=radius&limit=40&offset=0");
  });

  it("send a name that the list does not have to the search", async () => {
    answer = () => ({ rows: [], total: 0, unfiltered_total: 197, as_of: "2026-12-22" });
    await open("/conflicts?q=TOI-700%20d");
    expect(count()).toBe("0 of 197 candidates");
    expect(host.querySelector(".state__title")!.textContent).toBe("Nothing in this list for TOI-700 d");
    expect(host.querySelector(".state a")!.getAttribute("href")).toBe("/search?q=TOI-700%20d");
    expect(host.querySelector(".pager")).toBeNull();
    expect(file()).toBeUndefined();
  });

  /** "Nothing in this list for kepler-186" stood there until its twelve rows came. */
  it("are those of the list on the page while the next one is on its way", async () => {
    let come = () => {};
    const hold = () => void (held = new Promise((answered) => (come = answered)));
    const all = answer;
    const said = () => [count(), host.querySelector(".state")?.textContent, file()?.textContent, file()?.getAttribute("href")];
    answer = () => ({ rows: [], total: 0, unfiltered_total: 197, as_of: "2026-12-22" });
    await open("/conflicts?q=trappist&dramatic=true");
    const none = said();
    expect(none[0]).toBe("0 of 197 candidates");
    expect(none[1]).toMatch(/^Nothing in this list for trappistIt has only false positives that another/);
    hold();
    answer = all;
    await navigate("/conflicts?q=kepler-186");
    expect(said()).toEqual(none);
    await navigate("/conflicts");
    expect(said()).toEqual(none);
    await act(async () => come());
    const whole = ["197 candidates", undefined, "Download CSV (197 rows)", "/api/conflicts.csv?type=disposition"];
    expect(said()).toEqual(whole);
    hold();
    await navigate("/conflicts?q=kepler");
    expect(said()).toEqual(whole);
    await act(async () => come());
    expect(said()).toEqual([
      "3 of 197 candidates", undefined, "Download CSV (3 rows)", "/api/conflicts.csv?type=disposition&q=kepler",
    ]);
  });

  it("say so when nothing in the list is that sure", async () => {
    answer = () => ({ rows: [], total: 0, unfiltered_total: 197 });
    await open("/conflicts?tab=period&sigma=3");
    expect(host.querySelector(".state")!.textContent).toBe("Nothing in this listNo two values in it have margins that leave them 3σ apart.");
  });

  it("say by which name a row was found when it is not one of those it shows", async () => {
    answer = () => ({ rows: [{ ...verdicts.rows[0], found_as: "KOI K03728.01" }], total: 1, unfiltered_total: 197 });
    await open("/conflicts?q=koi-3728");
    expect(row("Kepler-1517 b")[0]).toBe("Kepler-1517 bKOI K03728.01");
  });

  // the new page can meet the old API for a moment during a deploy
  it("are not said to have worked when an API without them answers with the whole list", async () => {
    answer = () => ({ rows: verdicts.rows, total: 197 });
    await open("/conflicts?q=kepler");
    expect(count()).toBe("197 candidates");
    expect(host.querySelector(".listline")!.textContent).toContain("The filter does not work at the moment");
    expect(file()).toBeUndefined();
  });
});

describe("the CSV file", () => {
  it("has the rows on the page and the pages after it: its filters, and their number", async () => {
    await open("/conflicts?page=2");
    expect(file()!.getAttribute("href")).toBe("/api/conflicts.csv?type=disposition");
    expect(file()!.textContent).toBe("Download CSV (197 rows)");
    await navigate("/conflicts?q=55+Cnc&dramatic=true");
    expect(file()!.getAttribute("href")).toBe("/api/conflicts.csv?type=disposition&q=55+Cnc&dramatic=true");
    expect(file()!.textContent).toBe("Download CSV (3 rows)");
    // CSV has no place for a note, so the page says how old it is and whose data it holds
    expect(host.querySelector(".listline p")!.textContent).toBe(
      "3 of 197 candidates as of 2026-12-22, from the NASA Exoplanet Archive and ExoFOP",
    );
  });
});

describe("the list of periods", () => {
  it("stands among the tabs with its count, and says where the longest is a multiple of the shortest", async () => {
    answer = () => period;
    await open("/conflicts?tab=period");
    expect([...host.querySelectorAll(".tab")].map((t) => t.textContent)).toEqual([
      "Disposition197", "Planet radius3,218", "Period371", "Host Teff768",
    ]);
    expect(asked).toEqual(["?type=period&limit=40&offset=0"]);
    expect([...host.querySelectorAll("th")].map((h) => h.textContent)).toEqual([
      "Candidate", "Spread", "Range (days)", "Apart (σ)", "Host", "Who says what",
    ]);
    expect(row("TOI-2010 b")[2]).toBe("141.8 – 1,1358 times");
    // 1 day against 3.8 is no multiple
    expect(row("55 Cnc e")[2]).toBe("0.7365 – 2.808");
  });

  it("says how sure each gap is, and which two values say so", async () => {
    const tension = {
      sigma: 7.31,
      low: { value: 2391, err_plus: 100, err_minus: 87, by: "Gregory & Fischer 2010" },
      high: { value: 7586, err_plus: 727, err_minus: 727, by: "Wittenmyer et al. 2007" },
    };
    const rows = [
      { ...period.rows[0], target: "sure b", tension, min: 2391, max: 7586.4 },
      // the highest value has no margin, and the σ is not its own
      { ...period.rows[1], target: "unsure b", tension: { ...tension, sigma: 1.8 }, min: 2391, max: 9900 },
      { ...period.rows[2], target: "bare b", tension: null },
    ];
    answer = () => ({ rows, total: 3, unfiltered_total: 3 });
    await open("/conflicts?tab=period");
    expect(["sure b", "unsure b", "bare b"].map((name) => row(name)[3])).toEqual([
      "7.3", "1.82,391 and 7,586", "—",
    ]);
    const cells = [...host.querySelectorAll<HTMLElement>("tbody td:nth-child(4) > span:not(.cell-note)")];
    expect(cells.map((c) => c.style.color)).toEqual(["var(--conflict)", "", ""]);
    expect(cells.map((c) => c.title)).toEqual([
      "The margins do not explain the gap: 2,391\u00a0+100\u00a0−87 (Gregory & Fischer 2010) and 7,586\u00a0±\u00a0730 (Wittenmyer et al. 2007) are 7.3σ apart",
      expect.stringMatching(/^Of the values that disagree and have margins, these two .* are 1\.8σ apart, which their margins can explain$/),
      "No two of the values that are too far apart have margins",
    ]);
  });
});

describe("the landing page", () => {
  const links = () =>
    [...host.querySelectorAll<HTMLAnchorElement>('a[href^="/conflicts"]')].map((a) => [
      a.getAttribute("href"),
      a.querySelector(".conflict-row__count")?.textContent ?? a.textContent,
    ]);

  it("counts every list and opens it, and sends who wants all the dramatic cases to just those", async () => {
    counts = { ...stats, conflicts: { ...stats.conflicts, disposition_dramatic: 5 } };
    await open("/");
    expect(host.textContent).toContain("3,218 planet radii, 371 orbital periods and 768 host star");
    expect(links()).toEqual([
      ["/conflicts?tab=disposition", "197"],
      ["/conflicts?tab=radius", "3,218"],
      ["/conflicts?tab=period", "371"],
      ["/conflicts?tab=teff", "768"],
      ["/conflicts?dramatic=true", "all 5 in the conflict corpus →"],
    ]);
  });

  it("tells in words, not in the working group's codes, how the TESS candidates fared", async () => {
    await open("/");
    // a date's blank does not break
    const words = (e: Element) => e.textContent!.replace(/\s/g, " ");
    const tiles = [...host.querySelector(".grid--stats")!.children].map(words);
    expect(tiles.slice(1)).toEqual([
      "Awaiting a verdict5,310TESS candidates on ExoFOP's list, ambiguous ones included",
      "Confirmed by follow-up80TESS candidates marked confirmed since Jul 15",
      "Ruled out63TESS candidates marked false positive or false alarm since Jul 15",
    ]);
  });

  it("has every movement between two verdicts for whoever asks", async () => {
    await open("/");
    const panel = [...host.querySelectorAll(".panel")].find((p) => p.textContent!.startsWith("Verdicts on TESS"))!;
    const button = panel.querySelector(".story-more")!;
    const listed = () => [panel.querySelectorAll(".story-bars .story-move").length, button.textContent];
    expect(listed()).toEqual([7, "Show all 16 movements"]);
    await press("Show all 16 movements");
    expect(listed()).toEqual([16, "Show the largest movements"]);
    window.scrollBy = () => {};
    await press("Show the largest movements");
    expect(listed()).toEqual([7, "Show all 16 movements"]);
  });

  it("has the movements as they were left, on the way back from a planet", async () => {
    const { transitions } = stories.toi_verdicts;
    told = { ...stories, toi_verdicts_month: { ...stories.toi_verdicts_month, transitions } };
    await open("/");
    const shown = () => {
      const panel = [...host.querySelectorAll(".panel")].find((p) => p.textContent!.startsWith("Verdicts on TESS"))!;
      const span = panel.querySelector("[aria-pressed=true]")!.textContent!.replace(/\s/g, " ");
      return [span, panel.querySelectorAll(".story-bars .story-move").length];
    };
    await press("Show all 16 movements");
    expect(shown()).toEqual(["Since Jul 15", 16]);
    await press("Since Oct\u00a01");
    expect(shown()).toEqual(["Since Oct 1", 7]); // another list, which begins with its largest ones
    await press("Show all 16 movements");
    await navigate("/target/WASP-12%20b");
    await navigate(-1);
    expect(shown()).toEqual(["Since Oct 1", 16]);
    await navigate("/target/WASP-12%20b");
    await navigate("/"); // not the way back
    expect(shown()).toEqual(["Since Jul 15", 7]);
  });

  it("credits a place with a discovery, as a planet's page does, and does not say it found it", async () => {
    await open("/");
    expect([...host.querySelectorAll("thead th")].map((th) => th.textContent)).toContain("Credited to");
    const panel = [...host.querySelectorAll(".panel")].find((p) => p.textContent!.startsWith("Who found them"))!;
    expect(panel.querySelector(".story__headline")!.textContent).toBe(
      "The archive credits TESS with 107 of the 134 new planets (80%).",
    );
  });

  it("lets a size and its range part at the blank between them, not at the hyphen of the name", async () => {
    await open("/");
    const label = [...host.querySelectorAll(".story-bars__label")].find((l) =>
      l.textContent!.startsWith("Super-Earth"),
    )!;
    expect(label.textContent).toBe("Super-Earth 1.25 to 2");
    // the words of the range stay together (theme.css), and a blank among them would too
    expect(label.querySelector(".muted")!.textContent).toBe("1.25 to 2");
  });
});

/** VITE_API_MOCK=1 answers from files, by the API's rules. */
describe("the offline lists", () => {
  const offline = async () => {
    vi.stubEnv("VITE_API_MOCK", "1");
    vi.resetModules();
    const client = await import("../api/client");
    return async (...args: Parameters<typeof client.getConflicts>) => {
      const page = client.getConflicts(...args);
      await vi.advanceTimersByTimeAsync(200);
      return page;
    };
  };
  beforeEach(() => open("/elsewhere"));
  afterEach(() => vi.unstubAllEnvs());

  it.each([
    ["kepler 444", "radius", ["Kepler-444 e", "Kepler-444 c", "Kepler-444 f"]],
    // a number counts from its beginning, with the catalog's word or without
    ["TIC 2654", "period", ["TOI-2010 b"]],
    ["26547036", "period", ["TOI-2010 b"]],
    ["6547036", "period", []],
  ] as const)("find %s in the list of the %s conflicts", async (q, list, names) => {
    const page = await (await offline())(list, 40, 0, { q });
    expect(page.rows.slice(0, 3).map((r) => r.target)).toEqual(names);
    expect(page.unfiltered_total).toBe(40);
  });

  it("have the dramatic kind, a CSV file nowhere, and pages of what is left", async () => {
    const get = await offline();
    const { conflictsCsvUrl } = await import("../api/client");
    const page = await get("disposition", 2, 2, { dramatic: true });
    expect([page.rows.length, page.total]).toEqual([1, 3]);
    expect(conflictsCsvUrl("disposition", {})).toBeNull();
  });
});
