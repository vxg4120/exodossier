import { describe, expect, it, vi } from "vitest";
import { getTarget, searchTargets } from "../api/client";
import conflicts from "../api/fixtures/conflicts_disposition.json";
import lightcurves from "../api/fixtures/lightcurves.json";
import searchable from "../api/fixtures/search.json";
import targets from "../api/fixtures/targets.json";
import searchView from "../views/Search.tsx?raw";

vi.hoisted(() => vi.stubEnv("VITE_API_MOCK", "1"));

const finds = async (q: string) => (await searchTargets(q)).results.map((r) => r.target);
const opens = async (id: string) => (await getTarget(id)).candidate.name;
/** Together: every answer comes after the pause of a request. */
const allOpen = (ids: (string | number)[]) => Promise.all(ids.map((id) => opens(String(id))));

/** Without an API the site is served from the fixtures, by the rules of the API as far as the
    fixtures can tell (api/spellings.py, api/queries.py). */
describe("the offline search", () => {
  it("reads a name in any case, with or without its blanks and hyphens", async () => {
    for (const q of ["Kepler-444 e", "kepler-444e", "KEPLER444E"]) expect(await finds(q)).toEqual(["Kepler-444 e"]);
    for (const q of ["TIC 278892590", "TIC278892590", "278892590"]) {
      expect((await finds(q))[0]).toBe("TRAPPIST-1 b");
    }
    expect(await finds("-")).toEqual([]);
  });

  it("lists what the text names before what only begins with it, one row per planet", async () => {
    const hits = await finds("55 cnc");
    expect(hits.slice(0, 5)).toEqual(["55 Cnc b", "55 Cnc c", "55 Cnc d", "55 Cnc e", "55 Cnc f"]);
    expect(hits).toContain("55 Cnc B b"); // the companion star's planet, after them
    expect(new Set(hits).size).toBe(hits.length);
  });

  it("does not take a number for the row of that number", async () => {
    const [{ candidate_id }] = searchable.results;
    expect(await finds(String(candidate_id))).toEqual([]);
  });
});

describe("the offline dossiers", () => {
  it("open under the same spellings, and a TIC number is a star's", async () => {
    expect(await opens("trappist-1B")).toBe("TRAPPIST-1 b");
    expect(await opens("TIC 278892590")).toBe("TRAPPIST-1 b");
    const [row] = Object.keys(targets.targets);
    expect(await opens(row)).toBe(Object.values(targets.targets)[0].candidate.name);
    await expect(getTarget(`TIC ${row}`)).rejects.toThrow("No target resolves");
  });

  it("open for every example of the Search page", async () => {
    const examples = [...searchView.matchAll(/\{ planet: "([^"]+)"/g)].map((m) => m[1]);
    expect(examples.length).toBeGreaterThan(3);
    expect(await allOpen(examples)).toEqual(examples);
  });

  it("open by the address of a list's row as they do by its number", async () => {
    // the fixtures hold the dossiers of some of the rows only
    const rows = [
      ...conflicts.rows.map((r) => ({ ...r, name: r.target })),
      ...lightcurves.rows,
    ].filter((r) => String(r.candidate_id) in targets.targets);
    expect(rows.length).toBeGreaterThan(5);
    const byAddress = await allOpen(rows.map((r) => r.preferred_id));
    expect(byAddress).toEqual(await allOpen(rows.map((r) => r.candidate_id)));
  });
});
