// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { planetPath } from "../lib/planetLink";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// the pages as they are without an API, from the fixtures
vi.hoisted(() => vi.stubEnv("VITE_API_MOCK", "1"));
vi.mock("../lib/tour", () => ({ endTour: () => {}, maybeAutoStartTour: () => {}, startTour: () => {} }));

describe("planetPath", () => {
  it("links by what the planet goes by for good", () => {
    const row = { candidate_id: 4728, preferred_id: "K00377.01" };
    expect(planetPath(row, "Kepler-9 b")).toBe("/target/K00377.01");
    expect(planetPath({ ...row, preferred_id: "K2-52 b" }, "K2-52 b")).toBe("/target/K2-52%20b");
    expect(planetPath("PSR B1257+12 c")).toBe("/target/PSR%20B1257%2B12%20c");
  });
  it("links by name, then by number, when an older API sends no preferred_id", () => {
    expect(planetPath({ candidate_id: 4728 }, "K2-52 b")).toBe("/target/K2-52%20b");
    expect(planetPath({ candidate_id: 4728 }, "")).toBe("/target/4728");
    expect(planetPath({ candidate_id: 4728 })).toBe("/target/4728");
  });
  // the third Kepler-9 b of the graph: the name opens the first one
  it("does not link by a name that opens another planet", () => {
    expect(planetPath({ candidate_id: 4728, preferred_id: null }, "Kepler-9 b")).toBe("/target/4728");
  });
});

/* A link by candidate_id looks right on the day it is written. The nightly rebuild numbers the
   candidates again, and then it opens another planet. */
describe("a link to a planet", () => {
  const sources = import.meta.glob<string>(["../**/*.{ts,tsx}", "!../__tests__/**"], {
    query: "?raw",
    import: "default",
    eager: true,
  });
  /** The two places that may write the path: the route, and the requests to the API, whose own
      paths look the same. */
  const elsewhere: Record<string, RegExp> = {
    "../App.tsx": /<Route path="\/target\/:id"/g,
    "../api/client.ts": /realGet<\w+>\(`\/target\//g,
  };
  const withoutComments = (code: string) =>
    code.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/.*$/gm, "$1");
  // "/target/..." and "/target", but not ExoFOP's own page, ".../tess/target.php"
  const byHand = (code: string) => /\/target(?=[/"'`?#])|["'`]target\//.test(withoutComments(code));

  it("is built by planetPath and nowhere by hand", () => {
    const files = Object.keys(sources).filter((f) => f !== "../lib/planetLink.ts");
    expect(files).toContain("../views/Search.tsx");
    expect(files.length).toBeGreaterThan(40);
    const offenders = files.filter((f) => byHand(sources[f].replace(elsewhere[f] ?? /$^/, "")));
    expect(offenders).toEqual([]);
  });

  it("is seen by that check in every way of writing it", () => {
    expect(byHand("<Link to={`/target/${r.candidate_id}`}>")).toBe(true);
    expect(byHand('navigate("/target/" + id)')).toBe(true);
    expect(byHand('<Link to={["/target", id].join("/")}>')).toBe(true);
    expect(byHand('const url = "https://example.org"; navigate(`target/${id}`)')).toBe(true);
    expect(byHand('// see /target/4728\nconst column = { key: "target" }; /* /target/1 */')).toBe(false);
    expect(byHand("`https://exofop.ipac.caltech.edu/tess/target.php?id=${tic}`")).toBe(false);
  });

  let host: HTMLDivElement;
  let root: Root;
  beforeEach(() => {
    window.scrollTo = () => {};
    Element.prototype.scrollIntoView = () => {};
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
  });
  afterEach(async () => {
    await act(async () => root.unmount());
    host.remove();
  });

  it.each([
    ["/", "the sharpest disagreements"],
    ["/search?q=kepler-444", "the hits"],
    ["/search", "the examples"],
    ["/conflicts", "the disposition list"],
    ["/conflicts?tab=radius", "the radius list"],
    ["/conflicts?tab=teff", "the temperature list"],
    ["/papers", "the numbers that new papers changed"],
    ["/papers?tab=new", "the new planets"],
    ["/lightcurves", "the light-curve checks"],
    ["/followup", "the forecast's target"],
    ["/roman", "the imaged stars"],
    ["/planets", "the famous planets"],
    ["/target/TRAPPIST-1 b", "the planets of the same star"],
  ])("has no row number in it on %s (%s)", async (at) => {
    await act(async () => root.render(<MemoryRouter initialEntries={[at]}><App /></MemoryRouter>));
    const links = () => [...host.querySelectorAll('main a[href^="/target/"]')].map((a) => a.getAttribute("href")!);
    // the view's code and the fixtures take a moment, as a network would
    for (let wait = 0; wait < 200 && links().length === 0; wait++) {
      await act(async () => void (await new Promise((r) => setTimeout(r, 50))));
    }
    expect(links()).not.toEqual([]);
    expect(links().filter((href) => /^\/target\/\d+$/.test(href))).toEqual([]);
  });
});
