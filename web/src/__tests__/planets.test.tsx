import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { StaticRouter } from "react-router-dom/server";
import type { FamousPlanet, FamousPlanetsResponse } from "../api/types";
import fixture from "../api/fixtures/famous.json";
import { PlanetList, rangeText } from "../views/Planets";
import { TargetCard } from "../views/Target";
import { famousEntry } from "../lib/famous";
import targets from "../api/fixtures/targets.json";
import type { TargetDetail } from "../api/types";

const data = fixture as unknown as FamousPlanetsResponse;
const render = (el: JSX.Element) =>
  renderToStaticMarkup(<StaticRouter location="/planets">{el}</StaticRouter>);

const base: FamousPlanet = {
  name: "Kepler-452 b",
  aliases: ["Kepler-452b"],
  path: "/target/Kepler-452%20b",
  host: "Kepler-452",
  disposition: "CONFIRMED",
  radius_re: 1.63,
  period_days: 384.843,
  disc_facility: "Kepler",
  sources: ["NASA", "KOI"],
  conflicts: [],
  radius_range: null,
};

describe("famous planets list", () => {
  it("renders every planet in the fixture with its aliases, host and archives", () => {
    const html = render(<PlanetList planets={data.planets} />);
    for (const p of data.planets) {
      expect(html).toContain(p.name);
      for (const a of p.aliases) expect(html).toContain(a);
      // the host's own cell: every fixture host is also part of its planet's name
      if (p.host) expect(html).toContain(`<td>${p.host}</td>`);
    }
    expect(html).toContain(">NASA<");
    expect(html).toContain(">ExoFOP<");
  });

  it("links each row to the path the API gave", () => {
    const html = render(<PlanetList planets={data.planets} />);
    for (const p of data.planets) expect(html).toContain(`href="${p.path}"`);
  });

  it("shows the radius range only when the API sent one", () => {
    const without = render(<PlanetList planets={[base]} />);
    expect(without).toContain("1.63");
    expect(without).not.toContain("claims span");
    const withRange = render(<PlanetList planets={[{ ...base, radius_range: [1.5, 1.8] }]} />);
    expect(withRange).toContain("claims span 1.5 to 1.8");
  });

  it("keeps the search spellings out of the pinned first column", () => {
    // the first column is clipped on phones; the aliases get a column of their own
    const html = render(
      <PlanetList planets={[{ ...base, aliases: ["Proxima b", "Proxima Centauri b"] }]} />,
    );
    const firstCell = html.match(/<tbody><tr><td>(.*?)<\/td>/)?.[1] ?? "";
    expect(firstCell).toContain(base.name);
    expect(firstCell).not.toContain("Proxima b");
    expect(html).toContain(">Also written<");
    expect(html).toContain("Proxima b, Proxima Centauri b");
  });

  it("never prints the same number at both ends of a radius range", () => {
    expect(rangeText([1.5, 1.8])).toEqual(["1.5", "1.8"]);
    // four significant figures make these the same; each end is shown as the API sent it
    expect(rangeText([1.0731, 1.0734])).toEqual(["1.0731", "1.0734"]);
    const html = render(<PlanetList planets={[{ ...base, radius_range: [1.0731, 1.0734] }]} />);
    expect(html).toContain("claims span 1.0731 to 1.0734");
  });

  it("says the sources disagree, not the archives: two tables of one archive can differ", () => {
    const html = render(
      <PlanetList planets={[{ ...base, sources: ["NASA"], conflicts: ["planet_radius_re"] }]} />,
    );
    expect(html).toContain(">Sources disagree on<");
    expect(html).not.toContain("Archives disagree");
  });

  it("names the attributes in conflict in reader words", () => {
    const html = render(
      <PlanetList planets={[{ ...base, conflicts: ["disposition", "planet_radius_re"] }]} />,
    );
    expect(html).toContain("Disposition, Planet radius");
    expect(render(<PlanetList planets={[base]} />)).toContain(">nothing<");
  });

  it("shows the empty state when nothing resolved", () => {
    const html = render(<PlanetList planets={[]} />);
    expect(html).toContain("No planets to show");
    expect(html).not.toContain("<table");
  });
});

describe("famousEntry", () => {
  it("matches a target by the API's path or by name, and nothing else", () => {
    expect(famousEntry([base], "Kepler-452 b", null)).toBe(base);
    expect(famousEntry([base], "12345", "kepler-452 b")).toBe(base);
    expect(famousEntry([base], "12345", "Kepler-452 c")).toBeUndefined();
    expect(famousEntry([base], "12345", "")).toBeUndefined();
  });
});

describe("the target page's link back to /planets", () => {
  const detail = Object.values((targets as unknown as { targets: Record<string, TargetDetail> }).targets)[0];
  const renderCard = (famous?: FamousPlanet) =>
    renderToStaticMarkup(
      <StaticRouter location={`/target/${detail.candidate.candidate_id}`}>
        <TargetCard detail={detail} famous={famous} />
      </StaticRouter>,
    );

  it("shows the link when the target is on the famous list", () => {
    const entry = famousEntry([{ ...base, name: detail.candidate.name }], "0", detail.candidate.name);
    expect(entry).toBeDefined();
    const html = renderCard(entry);
    expect(html).toContain('href="/planets"');
    expect(html).toContain("Famous planets");
  });

  it("leaves the link out when the list failed or does not name the target", () => {
    expect(renderCard(undefined)).not.toContain('href="/planets"');
    expect(famousEntry([base], "0", detail.candidate.name)).toBeUndefined();
  });
});
