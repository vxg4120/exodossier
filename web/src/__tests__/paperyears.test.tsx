// @vitest-environment jsdom
import { flushSync } from "react-dom";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import targets from "../api/fixtures/targets.json";
import type { Assertion, AttributeGroup, TargetDetail } from "../api/types";
import { PaperYears } from "../components/PaperYears";
import { byPaper, histories, paperYear, valueAxis, yearTicks } from "../lib/papers";

const ADS = "https://ui.adsabs.harvard.edu/abs";
const details = Object.values(
  (targets as unknown as { targets: Record<string, TargetDetail> }).targets,
);
const planet = (name: string) => details.find((d) => d.candidate.name === name)!;

const claim = (value: string, year: number, over: Partial<Assertion> = {}): Assertion => ({
  source: "PS",
  value,
  canonical_disposition: null,
  source_ref: `Somebody et al. ${year}`,
  source_url: `${ADS}/${year}ApJ...999..${value.padStart(4, ".").slice(0, 4)}S/abstract`,
  observed_at: null,
  ...over,
});
const group = (attribute: string, assertions: Assertion[], resolved: number | null = null) =>
  ({ attribute, level: "candidate", unit: "d", kind: "numeric", conflict: false, resolved, assertions }) as AttributeGroup;

describe("the year a paper came out", () => {
  it.each([
    ["TICv8", `${ADS}/2019AJ....158..138S/abstract`, 2019],
    ["Bonomo et al. 2017", `${ADS}/2017A&A...602A.107B/abstract`, 2017],
    ["Trevascus et al. 2025", "https://scixplorer.org/abs/2025A%26A...698A..19T/abstract", 2025],
    // NASA's citation has the preprint's year, the paper's own code the journal's
    ["Hellier et al. 2008", `${ADS}/2009ApJ...690L..89H/abstract`, 2009],
    ["Gupta et al. 2024", "https://www.nature.com/articles/s41586-024-07688-3", 2024],
    ["Pepper et al. 2020a", null, 2020],
    // the number of a preprint is no year, though this one looks like one
    ["Somebody et al. 2021", "https://arxiv.org/abs/2005.12345", 2021],
    ["Q1-Q17 DR25 KOI Table", "https://exoplanetarchive.ipac.caltech.edu/docs/Kepler_KOI_docs.html", null],
    ["Calculated Value", null, null],
    [null, null, null],
  ])("is read for %s", (source_ref, source_url, year) => {
    expect(paperYear({ ...claim("1", 1999), source_ref, source_url })).toBe(year);
  });
});

describe("what papers give", () => {
  it("counts a value once that NASA's composite table repeats, and leaves out what has no year", () => {
    const said = claim("2.5", 2015);
    const found = byPaper(
      group("planet_radius_re", [
        claim("2.7", 2019),
        said,
        { ...said, source: "PSCOMPPARS" },
        claim("2.4", 2015),
        claim("2.6", 2017, { set_aside: "superseded_table" }),
        claim("0", 2018), // unknown
        { ...claim("9", 2020), source_ref: "ExoFOP", source_url: null },
      ]),
    );
    expect(found.map((v) => [v.year, v.value])).toEqual([[2015, 2.4], [2015, 2.5], [2019, 2.7]]);
  });

  const moved = [claim("10", 2001), claim("11", 2005), claim("12", 2009)];
  it.each([
    ["three years and a number that moved", moved, true],
    ["two years", [claim("10", 2001), claim("11", 2001), claim("12", 2009)], false],
    ["a number that stayed", [claim("10", 2001), claim("10.05", 2005), claim("10.09", 2009)], false],
    ["nothing", [], false],
  ])("has a history with %s: %#", (_, assertions, drawn) => {
    expect(histories([group("period_days", assertions)])).toHaveLength(drawn ? 1 : 0);
  });

  it("puts the planet before its star, and the size of its orbit only where the period stands still", () => {
    const names = (...attributes: string[]) =>
      histories(attributes.map((a) => group(a, moved))).map((h) => h.group.attribute);
    expect(names("teff_k", "epoch_bjd", "depth_ppm", "semi_major_axis_au", "planet_radius_re")).toEqual([
      "planet_radius_re",
      "semi_major_axis_au",
      "teff_k",
    ]);
    expect(names("semi_major_axis_au", "period_days")).toEqual(["period_days"]);
  });
});

describe("the axes", () => {
  it.each([
    [[0.7365, 2.817]],
    [[5196, 5250, 5318]],
    [[0.0141, 0.015]],
    [[250_000, 260_000]],
    [[2, 2.02]],
    [[0.05, 0.4]],
    [[1]],
    [[0.5, 86]], // in logarithms from here
    [[0.02, 8000]],
  ])("hold %j, with three round numbers or more to read them by", (numbers) => {
    const { at, ticks } = valueAxis(numbers);
    for (const v of [...numbers, ...ticks.map((t) => t.value)]) {
      expect(at(v)).toBeGreaterThanOrEqual(-1e-9);
      expect(at(v)).toBeLessThanOrEqual(1 + 1e-9);
    }
    expect(ticks.length).toBeGreaterThanOrEqual(2);
    expect(ticks.length).toBeLessThanOrEqual(8);
    expect(new Set(ticks.map((t) => t.text)).size).toBe(ticks.length);
  });

  it("do not blow a small difference up", () => {
    const { at } = valueAxis([100, 101]);
    expect(at(101) - at(100)).toBeLessThan(0.1);
  });

  it("write both ends of the years, and round ones that have room between them", () => {
    expect(yearTicks(1997, 2026, 4)).toEqual([1997, 2005, 2010, 2015, 2020, 2026]);
    expect(yearTicks(2016, 2021, 0.8)).toEqual([2016, 2017, 2018, 2019, 2020, 2021]);
    expect(yearTicks(2017, 2020, 4)).toEqual([2017, 2020]);
  });
});

describe("paper by paper", () => {
  const draw = (attributes: AttributeGroup[]) => {
    const box = document.createElement("div");
    box.innerHTML = renderToStaticMarkup(<PaperYears attributes={attributes} />);
    return box;
  };

  it("shows how a famous period was corrected", () => {
    const box = draw(planet("55 Cnc e").attributes);
    const names = [...box.querySelectorAll("figure")].map((f) => f.querySelector(".label")!.textContent);
    expect(names.slice(0, 3)).toEqual(["Planet radius (R⊕)", "Planet mass (M⊕)", "Orbital period (d)"]);
    const period = box.querySelectorAll("figure")[2];
    expect(period.querySelector("svg")!.getAttribute("aria-label")).toMatch(
      /^Orbital period in \d+ papers from 2004 to 2026: from 0\.7365 to 2\.8\d+ days\. This page shows 0\.7365 first\.$/,
    );
    // the papers before 2010 stand high, all the later ones low
    const at = [...period.querySelectorAll("circle")].map((c) => Number(c.getAttribute("cy")));
    expect(at.filter((y) => y < 40)).toHaveLength(2);
    expect(Math.min(...at.slice(2))).toBeGreaterThan(80);
    expect(period.querySelector("title")!.textContent).toMatch(/^2004\n2\.8\d* ± 0\.\d+ d, McArthur et al\. 2004/);
  });

  it("draws how far off a paper says its value can be, inside the picture, and none for a limit", () => {
    const box = draw([
      group("planet_mass_me", [
        claim("10", 2001, { err_plus: 2, err_minus: 1 }),
        claim("14", 2005, { err_plus: 500, err_minus: 13.9 }),
        claim("16", 2007, { err_plus: 1, err_minus: 1, qualifier: "upper_limit" }),
        claim("12", 2009),
      ]),
    ]);
    const plot = box.querySelector("figure")!;
    const y = (el: Element, name: string) => Number(el.getAttribute(name));
    const [first, second, ...others] = plot.querySelectorAll("line.chart-margin");
    expect(others).toHaveLength(0);
    const at = y(plot.querySelector("circle")!, "cy");
    expect((at - y(first, "y1")) / (y(first, "y2") - at)).toBeCloseTo(2, 5);
    for (const end of ["y1", "y2"]) {
      expect(y(second, end)).toBeGreaterThanOrEqual(0);
      expect(y(second, end)).toBeLessThanOrEqual(120);
    }
    // cut off at both ends, and it says so
    expect(plot.querySelectorAll("path.chart-margin")).toHaveLength(1);
    expect(second.nextElementSibling!.getAttribute("d")).toMatch(/^M.+M/);
    // and the values still use the picture
    const ys = [...plot.querySelectorAll("circle")].map((c) => y(c, "cy"));
    expect(Math.max(...ys) - Math.min(...ys)).toBeGreaterThan(25);
    expect(box.querySelector(".paper-years__key")!.textContent).toContain("value from one paper, and its margin");
  });

  it("tells a limit and an estimate from a measurement, and names only the kinds it shows", () => {
    const values = [
      claim("10", 2001, { qualifier: "msini" }),
      claim("14", 2005, { qualifier: "upper_limit" }),
      claim("12", 2009),
    ];
    const box = draw([group("planet_mass_me", values, 12)]);
    const plot = box.querySelector("figure")!;
    expect(plot.querySelectorAll("circle.is-hollow")).toHaveLength(1);
    expect(plot.querySelectorAll("path.is-hollow")).toHaveLength(1);
    expect(plot.querySelectorAll("circle:not(.is-hollow)")).toHaveLength(1);
    const key = box.querySelector(".paper-years__key")!.textContent;
    expect(key).toContain("minimum or estimate");
    expect(key).toContain("less than this");
    expect(key).not.toContain("more than this");
  });

  it("is as wide as half a sheet on paper, where two pictures stand side by side", () => {
    const width = vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(600);
    const box = document.createElement("div");
    const root = createRoot(box);
    flushSync(() => root.render(<PaperYears attributes={planet("55 Cnc e").attributes} />));
    const wide = () => box.querySelector("figure svg")!.getAttribute("viewBox")!.split(" ")[2];
    expect(wide()).toBe("600");
    window.dispatchEvent(new Event("beforeprint"));
    expect(wide()).toBe("320");
    root.unmount();
    width.mockRestore();
  });

  it("sets papers of one year side by side whose lines would run into each other", () => {
    const columns = (off: number) => {
      const values = ["10", "11", "12"].map((v) => claim(v, 2005, { err_plus: off, err_minus: off }));
      const plot = draw([group("teff_k", [claim("9", 2001), claim("9", 2003), ...values])]);
      return new Set([...plot.querySelectorAll("figure circle")].slice(2).map((c) => c.getAttribute("cx"))).size;
    };
    expect(columns(0.2)).toBe(1);
    expect(columns(0.7)).toBe(2); // the first and the third do not touch
    expect(columns(1.5)).toBe(3);
  });

  it("sets papers of one year with nearly one value side by side", () => {
    const values = [claim("10", 2001), claim("12", 2005), claim("12.01", 2005), claim("12.02", 2005), claim("14", 2009)];
    const xs = [...draw([group("teff_k", values)]).querySelectorAll("figure circle")].map((c) =>
      Number(c.getAttribute("cx")),
    );
    expect(new Set(xs).size).toBe(5);
  });

  it("keeps each dot at its own year, however long the axis", () => {
    // 1990 to 2026, and three papers of 2008 that would hide each other between two of its neighbors
    const values = [
      ...[1990, 2007, 2009].map((year) => claim("10", year)),
      claim("12", 2026),
      ...["10", "10.01", "10.02"].map((value) => claim(value, 2008)),
    ];
    const plot = draw([group("teff_k", values)]).querySelector("figure")!;
    const xs = [...plot.querySelectorAll("circle")].map((c) => Number(c.getAttribute("cx")));
    const perYear = (xs[6] - xs[0]) / 36;
    expect(new Set(xs).size).toBe(7);
    for (const x of xs.slice(2, 5)) expect(Math.abs(x - (xs[0] + 18 * perYear))).toBeLessThan(perYear / 2);
    // and so its tooltip is that of its year
    const bands = [...plot.querySelectorAll("rect")].map((r) => ({
      from: Number(r.getAttribute("x")),
      to: Number(r.getAttribute("x")) + Number(r.getAttribute("width")),
      year: Number(r.textContent!.slice(0, 4)),
    }));
    const over = (x: number) => bands.find((b) => b.from <= x && x <= b.to)!.year;
    expect(xs.map(over)).toEqual([1990, 2007, 2008, 2008, 2008, 2009, 2026]);
  });

  it("says a limit is one, and counts it in no range", () => {
    const name = (...values: Assertion[]) =>
      draw([group("planet_mass_me", values)]).querySelector("figure svg")!.getAttribute("aria-label");
    const limit = (value: string, year: number) => claim(value, year, { qualifier: "upper_limit" });
    expect(name(claim("13.1", 2011), claim("13.22", 2017), limit("2742", 2021))).toBe(
      "Planet mass in 3 papers from 2011 to 2021: from 13.1 to 13.22 d, and 1 upper limit.",
    );
    expect(name(limit("6.2", 2011), limit("9", 2017), limit("14", 2021))).toBe(
      "Planet mass in 3 papers from 2011 to 2021: 3 upper limits, from 6.2 to 14 d.",
    );
  });

  it("is not there for a planet without a history", () => {
    expect(draw(planet("K2-52 b").attributes).childElementCount).toBe(0);
    expect(draw([]).childElementCount).toBe(0);
  });
});
