// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import fixture from "../api/fixtures/lightcurves.json";
import { Lightcurves } from "../views/Lightcurves";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement;
let root: Root;

/** Open the page on these rows of the offline data and give each row's cells, by its planet. */
async function open(rows: { name: string }[] = fixture.rows, summary: object = fixture.summary) {
  vi.stubGlobal("fetch", async (url: string) => ({
    ok: true,
    status: 200,
    json: async () =>
      url.includes("/summary") ? summary : { rows, total: rows.length, limit: 40, offset: 0 },
  }));
  await act(async () =>
    root.render(
      <MemoryRouter initialEntries={["/lightcurves"]}>
        <Lightcurves />
      </MemoryRouter>,
    ),
  );
  const heads = [...host.querySelectorAll("th")].map((h) => h.textContent);
  const lines = [...host.querySelectorAll("tbody tr")].map((tr) =>
    [...tr.querySelectorAll("td")].map((td) => (td.textContent ?? "").replace(/\u00a0/g, " ").trim()),
  );
  return (planet: string, column: string) =>
    lines.find(([target]) => target.startsWith(planet))![heads.indexOf(column)];
}

beforeEach(() => {
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.unstubAllGlobals();
});

it("puts the result beside the planet's name, and what it means in the same cell", async () => {
  const cell = await open();
  // the first two columns are what a phone or a tablet shows before anyone scrolls
  expect([...host.querySelectorAll("th")].slice(0, 2).map((h) => h.textContent)).toEqual([
    "Target",
    "Result",
  ]);
  expect(cell("HD 106315 b", "Result")).toBe(
    "Missed strongest signal (SNR 33.9) is at 21.056 d, the period of HD 106315 c",
  );
  expect(cell("TOI-1836 c", "Result")).toBe("Signal at harmonic found at twice the catalog period");
  expect(cell("Kepler-1517 b", "Result")).toBe("Signal at catalog P");
  // noise that peaks at the catalog period is not a signal at the catalog period
  expect(cell("Kepler-1946 b", "Result")).toBe("No signal");
});

it("has the tiles in their place before the figures are there", async () => {
  const labels = () => [...host.querySelectorAll(".stat__label")].map((l) => l.textContent);
  const values = () => [...host.querySelectorAll(".stat__value")].map((v) => v.textContent);
  vi.stubGlobal("fetch", () => new Promise(() => {}));
  await act(async () => root.render(<MemoryRouter><Lightcurves /></MemoryRouter>));
  const before = labels();
  expect(before).toHaveLength(4);
  expect(values()).toEqual(["····", "····", "····", "····"]);
  const again = (...summary: Parameters<typeof open>) => {
    act(() => root.unmount());
    root = createRoot(host);
    return open(...summary);
  };
  await again();
  expect(labels()).toEqual(before);
  expect(values().join(" ")).toMatch(/^\d+\/\d+ \d+\/\d+ \d+\/\d+ \d+\/\d+$/);
  // a slice that has not been chosen yet has no 0 of 0
  await again([], { ...fixture.summary, discovery: { ...fixture.summary.discovery, with_signal: 0, targets: 0 } });
  expect(values()[2]).toBe("—");
});

it("has one sentence in place of tabs and tiles when nothing has been graded", async () => {
  await open([], { ...fixture.summary, state: "empty", targets: 0 });
  expect(host.querySelectorAll(".tab, .stat, .conflict-headline")).toHaveLength(0);
  expect(host.querySelector(".panel")!.textContent).toMatch(/No pipeline results on this server yet.*light curves/);
  act(() => root.unmount());
  root = createRoot(host);
  await open();
  expect(host.querySelectorAll(".tab")).toHaveLength(4);
});

it("has words for every verdict the API can give", async () => {
  const verdicts = Object.keys(fixture.summary.verdicts);
  await open(verdicts.map((verdict, i) => ({ ...fixture.rows[0], target_id: i, verdict })));
  const badges = [...host.querySelectorAll("tbody .badge")].map((b) => b.textContent ?? "");
  expect(badges).toHaveLength(verdicts.length);
  expect(new Set(badges).size).toBe(verdicts.length);
  for (const [i, verdict] of verdicts.entries()) {
    expect(badges[i]).toMatch(/^[A-Z]/); // a verdict without words is printed as its key
    expect(badges[i]).not.toBe(verdict);
  }
});

it("prints a period that is not known as words, never as 0 or a dash", async () => {
  const single = fixture.rows.find((r) => r.stratum === "single_transit")!;
  for (const known_period_days of [null, 0]) {
    const cell = await open([{ ...single, known_period_days } as (typeof fixture.rows)[number]]);
    expect(cell(single.name, "Catalog P (d)")).toBe("not known");
    expect(cell(single.name, "Result")).toBe(
      "Signal only one transit was seen; single dip SNR 25.3",
    );
  }
});
