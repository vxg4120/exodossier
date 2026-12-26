// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter, useNavigate, type NavigateFunction } from "react-router-dom";
import { StaticRouter } from "react-router-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { SearchResult } from "../api/types";
import { Results, Search } from "../views/Search";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const planet = (n: number): SearchResult => ({
  candidate_id: n,
  preferred_id: `HD ${n} b`,
  target: `HD ${n} b`,
  host: `HD ${n}`,
  tic_id: String(n),
  disposition: "CONFIRMED",
});
let hits: SearchResult[] = [];
/** While it is set, an answer waits for it. */
let held: Promise<void> | undefined;
const answer = (query: string, results: SearchResult[]) => ({ query, count: results.length, results });
vi.mock("../api/client", async (original) => ({
  ...(await original<object>()),
  searchTargets: async (q: string) => {
    await held;
    return answer(q, hits);
  },
}));

const noop = () => {};
// the server router: the example links need a router, and this one has no layout effect to warn about
const render = (el: JSX.Element) => renderToStaticMarkup(<StaticRouter location="/search">{el}</StaticRouter>);
const show = (results: SearchResult[], query = "HD") =>
  render(<Results query={query} found={answer(query, results)} loading={false} error={null} reload={noop} />);
const links = (html: string) => [...html.matchAll(/href="([^"]+)"/g)].map((m) => m[1]);

/** The result list's three non-list states. A failed search offers its own Retry: retyping the
    same query does not re-run the hook, so without the button the visitor had no way back. */
describe("Search results", () => {
  it("offers a retry when the search failed", () => {
    const html = render(
      <Results query="TOI" found={null} loading={false} error="Failed to fetch" reload={noop} />,
    );
    expect(html).toContain("Signal lost");
    expect(html).toContain(">Retry<");
  });
  it("echoes the query, says how a name and a number are written, and restores the examples when nothing matches", () => {
    const html = show([], "zzzzqqq");
    expect(html).toContain("No matches for");
    expect(html).toContain('<q class="state__q">zzzzqqq</q>');
    expect(html).toContain("Kepler-452 b");
    expect(html).toContain("TIC 278892590");
    expect(html).toContain('class="example-list"');
  });
  it("shows the examples alone before anything is typed", () => {
    const html = show([], "");
    expect(html).toContain("Try an example");
    expect(html).not.toContain("No matches");
  });

  it("says which name was found when the row shows another", () => {
    const html = show([{ ...planet(1), found_as: "Poltergeist" }, { ...planet(2), found_as: null }, planet(3)]);
    const meta = [...html.matchAll(/result-row__meta">(.*?)<\/span>/g)].map((m) => m[1].replace(/<[^>]+>/g, ""));
    expect(meta).toEqual(["found as Poltergeist · HD 1", "HD 2", "HD 3"]);
    // Pollux is the star, and its planet is called Thestias
    const star = show([{ ...planet(1), found_as: "Pollux", found_as_host: true }]);
    expect(star.replace(/<[^>]+>/g, "")).toContain("HD 1, found as Pollux · TIC 1");
  });

  it("links each planet by the address that outlives the nightly renumbering", () => {
    const twin = { ...planet(3), target: "Kepler-9 b", preferred_id: "K00377.01" };
    const older = { ...planet(4), preferred_id: undefined };
    expect(links(show([planet(1), twin, older]))).toEqual([
      "/target/HD%201%20b",
      "/target/K00377.01",
      "/target/HD%204%20b",
    ]);
  });
});

it("names a star once when its TIC number is its only name", () => {
  const html = show([{ ...planet(154926644), target: "TOI 7000.01", host: "TIC 154926644" }], "TOI-700");
  expect(html.match(/TIC 154926644/g)).toHaveLength(1);
  expect(show([planet(1)])).toContain("TIC 1<");
});

/** Every archive agrees on TOI-1836 b, which the example "disposition fight" used to open. That the
    claims behind the examples are real is checked on the built catalog (tests/test_finding_planets.py). */
it("offers examples that open the planet they tell about", () => {
  const html = show([], "");
  expect(links(html)).toContain("/target/TOI-1836%20c");
  expect(links(html)).not.toContain("/target/TOI-1836");
  for (const [, href, name] of html.matchAll(/href="\/target\/([^"]+)">([^<]+) · /g)) {
    expect(decodeURIComponent(href)).toBe(name);
  }
  expect(html).not.toMatch(/[—→]/);
});

describe("the count", () => {
  it.each([
    [0, "0 found"],
    [1, "1 found"],
    [7, "7 found"],
    [50, "first 50 · narrow the search"],
  ])("of %i hits calls none of them a planet: a row can be a false positive", async (n, words) => {
    hits = Array.from({ length: n }, (_, i) => ({ ...planet(i + 1), disposition: "FALSE_POSITIVE" }));
    const host = document.createElement("div");
    const root = createRoot(host);
    await act(async () => root.render(<MemoryRouter initialEntries={["/search?q=HD"]}><Search /></MemoryRouter>));
    expect(host.querySelector(".panel__meta")!.textContent).toBe(words);
    expect(host.querySelectorAll("a.result-row")).toHaveLength(n);
    await act(async () => root.unmount());
  });
});

/** Every letter took the list away, and the page with it; a screen reader heard of none of it. */
it("keeps its hits until the next ones are there, and speaks of the word that it has looked for", async () => {
  let go!: NavigateFunction;
  const Go = () => ((go = useNavigate()), null);
  let come = () => {};
  const look = (q: string, found: SearchResult[]) =>
    act(async () => {
      held = new Promise((answered) => (come = answered));
      hits = found;
      go(`/search?q=${q}`);
    });
  const host = document.createElement("div");
  const root = createRoot(host);
  await act(async () => root.render(<MemoryRouter initialEntries={["/search"]}><Go /><Search /></MemoryRouter>));
  // it is there before it has something to say: what comes with its words is not read
  const status = host.querySelector(".panel__meta [role=status]")!;
  const now = () => [
    status.textContent,
    host.querySelector(".state__q")?.textContent ?? host.querySelectorAll("a.result-row").length,
    host.querySelector(".panel__body [aria-busy]")?.className,
  ];
  expect(now()).toEqual(["", 0, undefined]);
  await look("HD", [planet(1), planet(2)]);
  expect(host.querySelector(".state__title")!.textContent).toBe("Searching…");
  await act(async () => come());
  expect(now()).toEqual(["2 found", 2, undefined]);
  await look("zzz", []);
  expect(now()).toEqual(["2 found", 2, "reloading"]);
  await act(async () => come());
  expect(now()).toEqual(["0 found", "zzz", undefined]);
  await look("HD+3", [planet(3)]);
  expect(now()).toEqual(["0 found", "zzz", "reloading"]);
  await act(async () => come());
  expect(now()).toEqual(["1 found", 1, undefined]);
  expect(host.contains(status)).toBe(true);
  await act(async () => root.unmount());
  held = undefined;
});
