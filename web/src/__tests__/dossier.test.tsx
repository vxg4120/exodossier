// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { StaticRouter } from "react-router-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import papersJson from "../api/fixtures/papers.json";
import targets from "../api/fixtures/targets.json";
import type { Assertion, AttributeGroup, LatestPapers, TargetDetail } from "../api/types";
import { archiveLinks } from "../lib/archives";
import { TargetCard } from "../views/Target";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const planet = (name: string) =>
  Object.values((targets as unknown as { targets: Record<string, TargetDetail> }).targets).find(
    (d) => d.candidate.name === name,
  )!;
const page = (detail: TargetDetail) => {
  const box = document.createElement("div");
  box.innerHTML = renderToStaticMarkup(
    <StaticRouter location="/target/x">
      <TargetCard detail={detail} />
    </StaticRouter>,
  );
  return box;
};
const badges = (detail: TargetDetail) => page(detail).querySelector(".idhead__badges")!.textContent;
const notes = (detail: TargetDetail) =>
  [...page(detail).querySelectorAll(".idhead__note")].map((n) => n.textContent);

/** A planet of the offline catalog with only some of its sources' claims. */
const by = (detail: TargetDetail, ...sources: string[]): TargetDetail => ({
  ...detail,
  conflict_attributes: [],
  attributes: detail.attributes
    .map((g) => ({ ...g, conflict: false, assertions: g.assertions.filter((a) => sources.includes(a.source)) }))
    .filter((g) => g.assertions.length > 0),
});

describe("the badge beside a planet's verdict", () => {
  // K00006.01 read "sources agree" on a page where every claim is the Kepler KOI table's
  it("names the source when there is only one, instead of saying that it agrees with itself", () => {
    expect(badges(by(planet("Kepler-1999 b"), "koi"))).toBe("Confirmedone source: Kepler KOI table");
    expect(badges(by(planet("TOI 2183.01"), "exofop_toi"))).toBe("Candidateone source: ExoFOP TOI list");
  });

  it("claims no more than that no disagreement is on record when there are several", () => {
    expect(badges(planet("TOI 2183.01"))).toBe("Candidateno disagreement recorded");
    expect(badges(planet("TRAPPIST-1 b"))).toBe("Confirmed1 conflicting attribute");
  });
});

describe("the names under a planet's own", () => {
  const lines = (detail: TargetDetail) =>
    [...page(detail).querySelectorAll(".idhead__host")].map((n) => n.textContent);
  const named = (owner: "candidate" | "star", ...names: string[]) =>
    names.map((id_value) => ({ id_type: "proper_name", id_value, source: "nea", confidence: 1, owner }));

  it("are what it and its star are called outside the catalogs", () => {
    const plain = planet("TRAPPIST-1 b");
    const detail = {
      ...plain,
      identifiers: [...plain.identifiers, ...named("candidate", "Lippershey", "Lipperhey"), ...named("star", "Lich")],
    };
    expect(lines(detail).slice(0, 2)).toEqual([
      "also called Lipperhey or Lippershey",
      "host TRAPPIST-1, also called Lich · TIC 278892590",
    ]);
    expect(lines(plain)[0]).toBe("host TRAPPIST-1 · TIC 278892590");
  });
});

describe("what new papers changed about a planet", () => {
  const papers = papersJson as LatestPapers;
  const of = (name: string): LatestPapers => ({
    ...papers,
    changed: papers.changed.filter((r) => r.name === name),
    first: papers.first.filter((r) => r.name === name),
    new: papers.new.filter((r) => r.name === name),
  });
  const plain = planet("TRAPPIST-1 b");
  const panel = (new_papers?: LatestPapers | null) =>
    [...page({ ...plain, new_papers }).querySelectorAll(".panel")].find(
      (p) => p.querySelector(".panel__title")!.textContent === "New papers",
    );
  const text = (e: Element) => e.textContent!.replaceAll("\u00a0", " ");

  it("stands above what every source says, with the numbers it is about", () => {
    const shown = panel(of("pi Men d"))!;
    expect(shown.nextElementSibling!.querySelector(".panel__title")!.textContent).toBe("Who says what");
    expect([...shown.querySelectorAll("td")].map(text)).toEqual([
      "Orbital period (d)",
      "120.3 +0.11 −0.098Harada et al. 2025",
      "123.1 ± 0.2Larsen et al. 2026",
      "+2.3%",
      "12.1",
      "Nov 19",
    ]);
    expect(text(shown.querySelector(".conflict-headline")!)).toBe(
      "“Before” is the number of the most recent earlier paper that gives one. What every source says is below. " +
        "What new papers changed on other planets",
    );
  });

  it("names the papers that brought a new one, and the day", () => {
    const line = (p: LatestPapers) => text(panel(p)!.querySelector(".conflict-headline")!);
    const debut = of("TOI-789 b");
    expect(line(debut)).toBe(
      "A new planet: NASA’s archive has had it since October 8, from Pagés Navarrete 2026 and Collier et al. 2026. " +
        "What new papers changed on other planets",
    );
    const corrected = { ...debut.new[0], released: "2025-11-01", corrected: true, also: [] };
    expect(line({ ...debut, new: [corrected] })).toContain(
      "NASA’s archive had it by November 1, 2025, from Pagés Navarrete 2026.",
    );
    const head = (p: LatestPapers) => text(panel(p)!.querySelector(".panel__meta")!);
    expect(head(debut)).toBe("released since September 19");
    expect(head({ ...debut, as_of: "2027-01-14" })).toBe("released since September 19, 2026");
  });

  it("is left out when there is nothing to say, and by an API from before it", () => {
    expect([panel(null), panel(undefined)]).toEqual([undefined, undefined]);
  });
});

describe("what the verdict leaves out", () => {
  it("says that NASA has dropped a planet its Kepler table still confirms", () => {
    expect(notes(planet("Kepler-854 b"))).toEqual([
      "NASA’s planet tables do not list this planet; only its Kepler table calls it confirmed.",
    ]);
  });

  it("says what controversial means", () => {
    expect(notes(planet("AU Mic e"))).toEqual([
      "NASA lists it as a planet and marks that papers have questioned it.",
    ]);
  });

  it("adds nothing to a plain verdict, nor to an answer from before the marks", () => {
    expect(notes(planet("TRAPPIST-1 b"))).toEqual([]);
    expect(notes({ ...planet("Kepler-854 b"), not_in_planet_tables: undefined })).toEqual([]);
  });
});

it("counts the others in the system by their verdicts, and the ones without", () => {
  const pair = planet("Kepler-404 b");
  const sibling = { ...pair.sibling_candidates[0], candidate_id: 1, name: "TOI 1.01", disposition: null };
  const meta = page({ ...pair, sibling_candidates: [...pair.sibling_candidates, sibling] });
  expect([...meta.querySelectorAll(".panel__meta")].pop()!.textContent).toBe(
    "1 confirmed · 1 false positive · 1 without a verdict",
  );
});

it("says under the table what the codes of its sources stand for", () => {
  const key = (detail: TargetDetail) =>
    [...page(detail).querySelectorAll(".source-key li")].map((li) => li.textContent);
  expect(key(by(planet("Kepler-1999 b"), "koi", "ps"))).toEqual([
    "koi Kepler KOI table",
    "ps NASA Archive, per publication",
  ]);
  const badges = [...page(planet("Kepler-1999 b")).querySelectorAll(".claims .badge--src")];
  expect(badges.length).toBeGreaterThan(0);
  for (const b of badges) expect(b.getAttribute("title")).not.toContain(b.textContent!);
});

it("calls a confirmed planet's own names a planet's, and a candidate's a candidate's", () => {
  const owners = (name: string) =>
    new Set([...page(planet(name)).querySelectorAll(".idpair__owner")].map((o) => o.textContent));
  expect(owners("TRAPPIST-1 b")).toEqual(new Set(["planet", "star"]));
  expect(owners("TOI 2183.01")).toEqual(new Set(["candidate", "star"]));
});

describe("the same signal on another star", () => {
  it("is linked, with the star's number and the verdict there", () => {
    const line = [...page(planet("TOI 2183.01")).querySelectorAll("p.footnote")][0];
    expect(line.textContent).toBe(
      "Same signal, also listed as TOI 1152.01 (TIC 237184773): false positive",
    );
    expect(line.querySelector("a")!.getAttribute("href")).toBe("/target/TOI%201152.01");
  });

  it("is not mentioned where there is none, or where the server does not know of such pairs", () => {
    for (const same_signal of [[], undefined]) {
      expect(page({ ...planet("TOI 2183.01"), same_signal }).textContent).not.toContain("Same signal");
    }
  });
});

describe("the archives' own pages", () => {
  const links = (detail: TargetDetail) => archiveLinks(detail).map((l) => [l.what, l.href]);
  const NASA = "https://exoplanetarchive.ipac.caltech.edu/overview/";
  const EXOFOP = "https://exofop.ipac.caltech.edu/tess/target.php?id=";

  it("are NASA's by the planet's name and ExoFOP's by the star's number", () => {
    expect(links(planet("TRAPPIST-1 b"))).toEqual([
      ["TRAPPIST-1 b", `${NASA}TRAPPIST-1%20b`],
      ["TIC 278892590", `${EXOFOP}278892590`],
    ]);
  });

  it("are found by a TOI or KOI number when the planet has no name", () => {
    expect(links(planet("TOI 2183.01"))[0]).toEqual(["TOI-2183.01", `${NASA}TOI-2183.01`]);
    const koi = planet("KOI K07378.02");
    expect(links({ ...koi, star: { ...koi.star, tic_id: null } })).toEqual([
      ["K07378.02", `${NASA}K07378.02`],
    ]);
  });

  it("leave NASA out for an entry only ExoFOP's community list has", () => {
    expect(links(planet("CTOI 26547036.01"))).toEqual([["TIC 26547036", `${EXOFOP}26547036`]]);
  });

  it("are marked as leading to another site", () => {
    const list = page(planet("TRAPPIST-1 b")).querySelector(".archive-links")!;
    expect(list.previousElementSibling!.textContent).toBe("On the archives’ own sites");
    expect([...list.querySelectorAll("a")].map((a) => a.textContent)).toEqual([
      "TRAPPIST-1 b at the NASA Exoplanet Archive",
      "TIC 278892590 at ExoFOP",
    ]);
  });
});

describe("a planet found by microlensing", () => {
  const values = (...pairs: [value: string, ref: string][]): AttributeGroup => ({
    attribute: "planet_mass_me",
    level: "candidate",
    unit: "M_earth",
    kind: "numeric",
    conflict: false,
    resolved: Number(pairs[0][0]),
    assertions: pairs.map(
      ([value, source_ref]) =>
        ({ source: "ps", value, source_ref, canonical_disposition: null, observed_at: null }) as Assertion,
    ),
  });
  const one = values(["3814", "Bachelet et al. 2022"], ["11760", "Bachelet et al. 2022"]);
  const said = (method: string, group: AttributeGroup) =>
    page({
      ...planet("TRAPPIST-1 b"),
      discovery: { method, year: 2022, facility: "MOA" },
      attributes: [group],
    }).textContent!.includes("several solutions can fit one light curve");

  it("has its paper's several solutions explained, not left to look like a dispute", () => {
    expect(said("Microlensing", one)).toBe(true);
    expect(said("Transit", one)).toBe(false);
    expect(said("Microlensing", values(["1", "Doe et al. 2027"], ["2", "Roe et al. 2028"]))).toBe(false);
  });
});

describe("the figures at the top", () => {
  const figures = (detail: TargetDetail) =>
    Object.fromEntries(
      [...page(detail).querySelectorAll(".kv__item")].map((item) => [
        item.querySelector(".kv__k")!.textContent,
        item.querySelector(".kv__v")!.textContent!.replaceAll("\u00a0", " "),
      ]),
    );

  it("say how far off each can be, as the table below does", () => {
    expect(figures(planet("55 Cnc e"))).toMatchObject({
      "Period (d)": "0.7365", // good to more digits than are printed
      "Radius (R⊕)": "1.875 ± 0.029",
      "Mass (M⊕)": "7.99 +0.32 −0.33",
      "Host Teff (K)": "5,172 ± 18",
    });
  });

  it("put what kind of number it is behind the margin", () => {
    const { candidate, attributes, ...rest } = planet("55 Cnc e");
    const atLeast = {
      ...rest,
      candidate: { ...candidate, qualifiers: { planet_mass_me: "msini" as const } },
      attributes: attributes.map((g) =>
        g.attribute === "planet_mass_me"
          ? { ...g, resolved_qualifier: "msini" as const, assertions: g.assertions.map((a) => ({ ...a, qualifier: "msini" as const })) }
          : g,
      ),
    };
    expect(figures(atLeast)["Mass (M⊕)"]).toBe("7.99 +0.32 −0.33 minimum");
  });

  it("stand alone where no margin was published", () => {
    const { attributes, ...rest } = planet("55 Cnc e");
    const bare = attributes.map((g) => ({
      ...g,
      assertions: g.assertions.map((a) => ({ ...a, err_plus: null, err_minus: null })),
    }));
    expect(figures({ ...rest, attributes: bare })["Radius (R⊕)"]).toBe("1.875");
    expect(page({ ...rest, attributes: bare }).textContent).not.toContain("The margin after ±");
  });

  // it was explained only where two sources disagree and both have margins
  it("are explained wherever one stands, and the σ where there is one", () => {
    const { attributes, ...rest } = planet("55 Cnc e");
    const agreed = attributes.map((g) => ({ ...g, conflict: false, tension: null }));
    const text = page({ ...rest, attributes: agreed }).textContent;
    expect(text).toContain("The margin after ± is how far off a value probably is");
    expect(text).not.toContain("σ weighs");
    expect(page({ ...rest, attributes }).textContent).toContain(
      "σ weighs the gap between two values against both their margins, and from 3σ on the margins do not explain it.",
    );
  });
});

describe("how far a planet is from its star", () => {
  const apart: AttributeGroup = {
    attribute: "semi_major_axis_au",
    level: "candidate",
    unit: "au",
    kind: "numeric",
    conflict: false,
    resolved: 2.6,
    assertions: [{ source: "ps", value: "2.6", source_ref: null, canonical_disposition: null, observed_at: null }],
  };
  const labels = (method: string) => {
    const detail = planet("TRAPPIST-1 b");
    const shown = page({
      ...detail,
      candidate: { ...detail.candidate, semi_major_axis_au: 2.6 },
      discovery: { method, year: 2022, facility: "MOA" },
      attributes: [apart],
    });
    return [
      [...shown.querySelectorAll(".kv__k")].map((k) => k.textContent).find((k) => /au/.test(k!)),
      shown.querySelector(".claims__attr")!.firstChild!.textContent!.trim(),
    ];
  };

  it("is the size of its orbit, or a separation when it was seen beside the star", () => {
    expect(labels("Transit")).toEqual(["Orbit size (au)", "Orbit size"]);
    expect(labels("Microlensing")).toEqual(["Separation (au)", "Separation"]);
    expect(labels("Imaging")).toEqual(["Separation (au)", "Separation"]);
  });
});

describe("a planet's page as a whole", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("has the planet's name as its one main heading", () => {
    const headings = [...page(planet("HD 106315 c")).querySelectorAll("h1")];
    expect(headings.map((h) => h.textContent)).toEqual(["HD 106315 c"]);
  });

  it("explains a period of TESS that is many times the resolved one, in its row", () => {
    const row = [...page(planet("HD 106315 c")).querySelectorAll(".claims tbody tr")].find((r) =>
      r.textContent!.startsWith("Orbital period"),
    )!;
    expect(row.querySelector(".claims__note")!.textContent).toBe(
      "TESS lists 58 times this period: it probably saw too few transits to tell.",
    );
  });

  it("shows the key only above a table that has a drawing", () => {
    expect(page(planet("TRAPPIST-1 b")).querySelectorAll(".claims-bar .strip-key")).toHaveLength(3);
    expect(page(planet("TOI 2183.01")).querySelectorAll(".strip, .strip-key")).toHaveLength(0);
  });

  it("gives the claims as a file named after the planet", () => {
    const made = vi.fn((_: Blob) => "blob:claims");
    vi.stubGlobal(
      "URL",
      class extends URL {
        static createObjectURL = made;
        static revokeObjectURL = () => {};
      },
    );
    const names: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      names.push(this.download);
    });
    const box = document.createElement("div");
    const root = createRoot(box);
    act(() =>
      root.render(
        <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
          <TargetCard detail={planet("HD 106315 c")} />
        </MemoryRouter>,
      ),
    );
    act(() => box.querySelector<HTMLButtonElement>(".claims-bar button")!.click());
    expect(names).toEqual(["HD_106315_c_claims.csv"]);
    expect(made.mock.calls[0][0].size).toBeGreaterThan(5000);
    act(() => root.unmount());
  });

  it("still renders an answer from before any of this", () => {
    const { attributes, not_in_planet_tables: _n, same_signal: _s, ...rest } = planet("TRAPPIST-1 b");
    const old = {
      ...rest,
      attributes: attributes.map((g) => ({
        ...g,
        assertions: g.assertions.map(({ set_aside: _a, source_url: _u, qualifier: _q, ...a }) => a),
      })),
    } as TargetDetail;
    const text = page(old).textContent!;
    expect(text).toContain("6 references: lowest Ducrot et al. 2020, highest ExoFOP");
    expect(text).not.toContain("undefined");
    expect(text).not.toContain("set aside.");
  });
});
