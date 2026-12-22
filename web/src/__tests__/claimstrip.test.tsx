// @vitest-environment jsdom
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import targets from "../api/fixtures/targets.json";
import type { Assertion, AttributeGroup, TargetDetail } from "../api/types";
import { ClaimStrip, isDrawn } from "../components/ClaimStrip";

const details = Object.values(
  (targets as unknown as { targets: Record<string, TargetDetail> }).targets,
);
const of = (planet: string, attribute: string) =>
  details
    .find((d) => d.candidate.name === planet)!
    .attributes.find((g) => g.attribute === attribute)!;

const group = (...assertions: [source: string, value: string, over?: Partial<Assertion>][]) =>
  ({
    attribute: "teff_k",
    level: "star",
    unit: "K",
    kind: "numeric",
    conflict: false,
    resolved: null,
    assertions: assertions.map(([source, value, over]) => ({
      source,
      value,
      canonical_disposition: null,
      source_ref: null,
      observed_at: null,
      ...over,
    })),
  }) as AttributeGroup;

function draw(g: AttributeGroup) {
  const box = document.createElement("div");
  box.innerHTML = renderToStaticMarkup(<ClaimStrip group={g} />);
  const num = (el: Element, name: string) => Number(el.getAttribute(name));
  const dots = [...box.querySelectorAll("circle")].map((el) => ({
    x: num(el, "cx"),
    y: num(el, "cy"),
    lane: el.closest("g")!.querySelector("text")!.textContent!,
    hollow: el.classList.contains("is-hollow"),
    aside: el.classList.contains("is-aside"),
  }));
  const resolved = box.querySelector(".strip__resolved");
  const lines = [...box.querySelectorAll("line.chart-margin")].map((el) => ({
    from: num(el, "x1"),
    to: num(el, "x2"),
    y: num(el, "y1"),
    aside: el.classList.contains("is-aside"),
    /** the x of the tip of each arrow at its ends */
    arrows: [...(el.nextElementSibling?.getAttribute("d") ?? "").matchAll(/L([\d.]+),[\d.]+L/g)].map((m) => Number(m[1])),
  }));
  return {
    svg: box.querySelector("svg"),
    dots,
    lines,
    resolved: resolved && num(resolved, "x1"),
    name: box.querySelector("svg")?.getAttribute("aria-label"),
    ends: [...box.querySelectorAll(".story-value")].map((el) => ({
      text: el.textContent!,
      x: num(el, "x"),
    })),
    log: box.textContent!.includes("log scale"),
    tips: [...box.querySelectorAll("title")].map((el) => el.textContent!),
  };
}

describe("whether claims are drawn", () => {
  it("needs three numbers, not all on one spot", () => {
    expect(isDrawn(group(["ps", "2500"], ["ps", "2600"], ["koi", "2700"]))).toBe(true);
    expect(isDrawn(group(["ps", "2500"], ["koi", "2700"]))).toBe(false);
    expect(isDrawn(of("TRAPPIST-1 b", "disposition"))).toBe(false);
    // a percent apart can be told apart; 8.7393 and 8.7397 days cannot
    expect(isDrawn(group(["ps", "4376"], ["ps", "4390"], ["koi", "4406"]))).toBe(true);
    expect(isDrawn(of("Kepler-1999 b", "period_days"))).toBe(false);
    expect(renderToStaticMarkup(<ClaimStrip group={of("Kepler-1999 b", "period_days")} />)).toBe("");
  });

  it("leaves out the epochs, which are different transits and no disagreement", () => {
    // twenty years of them, as HD 209458 b has
    const years = group(["ps", "2451370"], ["ps", "2455000"], ["pscomppars", "2459100"]);
    expect(isDrawn(years)).toBe(true);
    expect(isDrawn({ ...years, attribute: "epoch_bjd" })).toBe(false);
  });
});

describe("the drawing", () => {
  it("shows five papers side by side and the default of TESS far away", () => {
    const { dots, resolved, name, log, ends, tips } = draw(of("TRAPPIST-1 b", "teff_k"));
    const [papers, defaults] = [dots.filter((d) => !d.aside), dots.filter((d) => d.aside)];
    expect([papers.length, defaults.length]).toEqual([6, 3]);
    expect(papers.some((d) => d.hollow)).toBe(false);
    expect(defaults.every((d) => d.hollow)).toBe(true);
    for (const d of papers) expect(Math.abs(d.x - resolved!)).toBeLessThan(5);
    for (const d of defaults) expect(d.x - resolved!).toBeGreaterThan(200);
    expect(ends.map((e) => e.text)).toEqual(["2,520", "5,780"]);
    expect(log).toBe(false);
    expect(name).toBe(
      "Host Teff: 9 claims by 4 sources, from 2,520 to 5,780 K, 3 of the 9 set aside. " +
        "6 lie within 5% of the resolved value, 2,566.",
    );
    expect(tips).toContain("5,780 K, ExoFOP (TESS default, not measured)");
    expect(tips.find((t) => t.includes("Ducrot"))).toContain("2,520 ± 39 K, Ducrot et al. 2020\n");
  });

  it("goes to a log scale, and says so, when the largest is more than ten times the smallest", () => {
    for (const [planet, attribute] of [
      ["HD 106315 c", "period_days"],
      ["Kepler-1999 b", "planet_radius_re"],
    ]) {
      expect(draw(of(planet, attribute)).log).toBe(true);
    }
    expect(draw(group(["ps", "1"], ["ps", "3"], ["koi", "10"])).log).toBe(false);
  });

  it("draws an estimate and a limit hollow, and only what is set aside faint", () => {
    const { dots, name } = draw(
      group(
        ["ps", "10"],
        ["ps", "20", { qualifier: "upper_limit" }],
        ["pscomppars", "30", { qualifier: "calculated" }],
        ["koi", "40", { set_aside: "larger_than_sun" }],
      ),
    );
    // in words too: the limit is no measured value
    expect(name).toBe("Host Teff: 4 claims by 3 sources, from 10 to 40 K, and 1 upper limit, 1 of the 4 set aside.");
    expect(dots.map((d) => [d.lane, d.hollow, d.aside])).toEqual([
      ["ps", false, false],
      ["ps", true, false],
      ["pscomppars", true, false],
      ["koi", true, true],
    ]);
  });

  it("does not stretch a percent into a dispute", () => {
    const { dots } = draw(group(["ps", "990"], ["ps", "995"], ["koi", "1000"]));
    const xs = dots.map((d) => d.x);
    expect(Math.max(...xs) - Math.min(...xs)).toBeLessThan(40); // of a plot of some 270 px
  });

  it("keeps up to five claims of one value apart, above and below each other", () => {
    const { dots } = draw(
      group(...Array.from({ length: 5 }, () => ["ps", "5000"] as [string, string]), ["koi", "6000"]),
    );
    const ps = dots.filter((d) => d.lane === "ps");
    expect(new Set(ps.map((d) => d.x)).size).toBe(1);
    expect(new Set(ps.map((d) => d.y)).size).toBe(5);
  });

  it("draws a margin as a line through its dot, and none for a limit", () => {
    const { dots, lines } = draw(
      group(
        ["ps", "5000", { err_plus: 200, err_minus: 100 }],
        ["ps", "5600", { err_plus: 300, err_minus: 300, qualifier: "upper_limit" }],
        ["koi", "6000", { err_plus: 100, err_minus: 100, set_aside: "superseded_table" }],
        ["koi", "6300"],
        ["nea_toi", "5500", { err_plus: 50 }], // given for one side, meant for both
      ),
    );
    expect(lines.map((l) => l.aside)).toEqual([false, true, false]);
    const [ps, koi, toi] = lines;
    const dot = (lane: string) => dots.find((d) => d.lane === lane)!;
    expect(ps.y).toBe(dot("ps").y);
    expect((ps.to - dot("ps").x) / (dot("ps").x - ps.from)).toBeCloseTo(2, 5);
    for (const [line, lane] of [[koi, "koi"], [toi, "nea_toi"]] as const) {
      expect(line.to - dot(lane).x).toBeCloseTo(dot(lane).x - line.from, 5);
    }
  });

  it("puts claims whose lines would touch above and below each other", () => {
    const wide = { err_plus: 400, err_minus: 400 };
    const lone = draw(group(["ps", "5000"], ["ps", "5300"], ["ps", "5600"]));
    expect(new Set(lone.dots.map((d) => d.y)).size).toBe(1);
    const crossed = draw(group(["ps", "5000", wide], ["ps", "5300", wide], ["ps", "5600", wide]));
    expect(new Set(crossed.lines.map((l) => l.y)).size).toBe(3);
  });

  it("does not let one endless margin squeeze the values into a corner", () => {
    const { dots, lines, svg } = draw(
      group(["ps", "1000"], ["ps", "2000", { err_plus: 90_000, err_minus: 1_990 }], ["koi", "3000"]),
    );
    const xs = dots.map((d) => d.x);
    expect(Math.max(...xs) - Math.min(...xs)).toBeGreaterThan(130); // of a plot of some 270 px
    expect(lines[0].to).toBeLessThanOrEqual(Number(svg!.getAttribute("width")));
  });

  it("ends a line in an arrow where it goes on beyond the picture, and only there", () => {
    const others = [["ps", "2000"], ["koi", "3000"]] as [string, string][];
    const arrows = (over: Partial<Assertion>) => {
      const [line] = draw(group(["ps", "1900", over], ...others)).lines;
      return line.arrows.map((x) => (x === line.from ? "left" : x === line.to ? "right" : x));
    };
    expect(arrows({ err_plus: 300, err_minus: 300 })).toEqual([]);
    expect(arrows({ err_plus: 90_000, err_minus: 300 })).toEqual(["right"]);
    expect(arrows({ err_plus: 300, err_minus: 1_899 })).toEqual(["left"]);
    expect(arrows({ err_plus: 90_000, err_minus: 1_899 })).toEqual(["left", "right"]);
  });

  it("reaches the left end of a log scale for a value that can be nothing at all", () => {
    const { dots, lines, log } = draw(
      group(["ps", "1", { err_plus: 1, err_minus: 1 }], ["ps", "30"], ["koi", "300"]),
    );
    expect(log).toBe(true);
    expect(Number.isFinite(lines[0].from)).toBe(true);
    expect(lines[0].from).toBeLessThan(dots[0].x - 20);
  });

  it("holds every claim of the offline planets, the larger to the right, with both numbers in it", () => {
    let drawn = 0;
    let withLines = 0;
    for (const g of details.flatMap((d) => d.attributes).filter(isDrawn)) {
      drawn += 1;
      const { svg, dots, lines, ends, resolved } = draw(g);
      const width = Number(svg!.getAttribute("width"));
      const height = Number(svg!.getAttribute("height"));
      expect(dots).toHaveLength(g.assertions.length);
      for (const d of dots) {
        expect(d.x).toBeGreaterThan(0);
        expect(d.x).toBeLessThan(width);
        expect(d.y).toBeGreaterThan(0);
        expect(d.y).toBeLessThan(height);
      }
      withLines += Math.min(lines.length, 1);
      for (const l of lines) {
        expect(l.from).toBeGreaterThan(0);
        expect(l.to).toBeLessThanOrEqual(width);
        // through its own dot
        expect(dots.some((d) => d.y === l.y && l.from <= d.x && d.x <= l.to)).toBe(true);
      }
      for (const lane of new Set(dots.map((d) => d.lane))) {
        const xs = dots.filter((d) => d.lane === lane).map((d) => d.x);
        expect(xs).toEqual([...xs].sort((a, b) => a - b));
      }
      if (typeof g.resolved === "number") expect(resolved).not.toBeNull();
      // 7.2 px a character: the two numbers neither touch nor leave the picture
      const [lo, hi] = ends.map((e) => ({ ...e, half: (e.text.length * 7.2) / 2 }));
      expect(lo.x - lo.half).toBeGreaterThanOrEqual(-0.01);
      expect(hi.x + hi.half).toBeLessThanOrEqual(width + 0.01);
      expect(hi.x - hi.half).toBeGreaterThan(lo.x + lo.half);
    }
    expect(drawn).toBeGreaterThan(100);
    expect(withLines).toBeGreaterThan(80);
  });
});
