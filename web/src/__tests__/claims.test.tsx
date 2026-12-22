import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import type { Assertion, AttributeGroup, Qualifier, SetAside } from "../api/types";
import { WhoSaysWhat, summarize } from "../components/WhoSaysWhat";
import { severalSolutions } from "../lib/claims";
import { fmtQualified, qualifierTitle } from "../lib/qualifiers";

const claim = (
  source: string,
  value: string,
  qualifier: Qualifier | null = null,
  ref: string | null = null,
  over: Partial<Assertion> = {},
) =>
  ({
    source,
    value,
    qualifier,
    canonical_disposition: null,
    source_ref: ref,
    observed_at: null,
    ...over,
  }) as Assertion;

const group = (over: Partial<AttributeGroup>): AttributeGroup => ({
  attribute: "planet_mass_me",
  level: "candidate",
  unit: "M_earth",
  kind: "numeric",
  conflict: false,
  resolved: null,
  assertions: [],
  ...over,
});

/** A source's measurements, minimum masses, estimates and limits are four different statements:
    they never share a range. */
describe("summarize", () => {
  it("keeps each kind of claim in a range of its own, measurements first", () => {
    const [ps] = summarize([
      claim("ps", "289.2", "msini"),
      claim("ps", "254.3"),
      claim("ps", "240", "msini"),
      claim("ps", "267"),
      claim("ps", "300", "upper_limit"),
    ]);
    expect(ps.parts).toEqual([
      { qualifier: null, min: 254.3, max: 267, count: 2, margin: null },
      { qualifier: "msini", min: 240, max: 289.2, count: 2, margin: null },
      { qualifier: "upper_limit", min: 300, max: 300, count: 1, margin: null },
    ]);
    expect(ps.count).toBe(5);
  });

  it("reads an answer from before the qualifiers and the margins existed as plain values", () => {
    const old = { ...claim("ps", "1.5"), qualifier: undefined } as Assertion;
    expect(summarize([old])[0].parts).toEqual([
      { qualifier: null, min: 1.5, max: 1.5, count: 1, margin: null },
    ]);
  });

  it("gives a value its margin, and a range none", () => {
    const [low, high] = [
      claim("ps", "1.5", null, "Dai et al. 2017", { err_plus: 0.1, err_minus: 0.1 }),
      claim("ps", "1.9", null, "Fulton & Petigura 2018", { err_plus: 0.2, err_minus: 0.2 }),
    ];
    expect(summarize([low])[0].parts[0].margin).toBe("± 0.1");
    expect(summarize([low, high])[0].parts[0].margin).toBeNull();
  });

  it("does not cite the archive's calculation as if it were a paper", () => {
    const [c] = summarize([claim("pscomppars", "13.9", "calculated", "Calculated Value")]);
    expect(c.ref).toBeNull();
    expect(summarize([claim("ps", "1.5", null, "Dai et al. 2017")])[0].ref).toBe("Dai et al. 2017");
  });
});

describe("WhoSaysWhat", () => {
  it("labels an estimate beside its value, in the claims and in the resolved column", () => {
    const html = renderToStaticMarkup(
      <WhoSaysWhat
        attributes={[
          group({
            attribute: "planet_radius_re",
            unit: "R_earth",
            resolved: 13.9,
            resolved_qualifier: "calculated",
            assertions: [claim("pscomppars", "13.9", "calculated")],
          }),
        ]}
      />,
    );
    expect(html.match(/estimate</g)).toHaveLength(2);
    expect(html).toContain("estimated it from the planet&#x27;s mass");
  });

  it("gives the resolved verdict in the words of the claims beside it, not as the graph's code", () => {
    const html = renderToStaticMarkup(
      <WhoSaysWhat
        attributes={[
          group({
            attribute: "disposition",
            kind: "disposition",
            resolved: "FALSE_POSITIVE",
            assertions: [claim("koi", "FALSE POSITIVE", null, null, { canonical_disposition: "FALSE_POSITIVE" })],
          }),
        ]}
      />,
    );
    expect(html).toContain('<span class="claims__resolved">False positive</span>');
    expect(html).not.toContain("FALSE_POSITIVE");
  });

  it("does not colour an estimate as part of a disagreement it has no vote in", () => {
    const html = renderToStaticMarkup(
      <WhoSaysWhat
        attributes={[
          group({
            attribute: "planet_radius_re",
            conflict: true,
            assertions: [claim("ps", "1"), claim("koi", "2"), claim("pscomppars", "13.9", "calculated")],
          }),
        ]}
      />,
    );
    expect(html).toContain('<span class="claim__val is-apart">13.9</span>');
    expect(html).toContain('<span class="claim__val">1</span>');
  });
});

describe("two limits of one kind", () => {
  it("carry the sign at both ends, so the second does not read as a value", () => {
    const html = renderToStaticMarkup(
      <WhoSaysWhat
        attributes={[group({ assertions: [claim("ps", "36", "upper_limit"), claim("ps", "9.1", "upper_limit")] })]}
      />,
    );
    expect(html).toContain('<span class="claim__val is-apart">&lt; 9.1 – &lt; 36</span>');
  });
});

const table = (over: Partial<AttributeGroup>) =>
  renderToStaticMarkup(<WhoSaysWhat attributes={[group(over)]} />).replaceAll("&#x27;", "'");
/** The words of a piece of markup, a space between two elements. */
const words = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
const ADS = "https://ui.adsabs.harvard.edu/abs/";

/** A range was printed with the first paper found under it: TRAPPIST-1 b's host had
    "2,520 – 5,780, Gillon et al. 2017", of which that paper says neither. */
describe("who said it", () => {
  const teff = [
    claim("ps", "2559", null, "Gillon et al. 2017"),
    claim("ps", "2520", null, "Ducrot et al. 2020", { source_url: `${ADS}ducrot` }),
    claim("ps", "2700", null, "Agol et al. 2021"),
    claim("ps", "2700", null, "Aaron et al. 2022"),
  ];

  it("names whose the two ends of a range are, and credits no single paper with it", () => {
    const [ps] = summarize(teff);
    expect(ps.ref).toBeNull();
    const html = table({ attribute: "teff_k", unit: "K", assertions: teff });
    expect(html).toContain('<span class="claim__val">2,520 – 2,700</span>');
    expect(html).toContain(
      "<summary>4 references: lowest Ducrot et al. 2020, highest Agol et al. 2021 and 1 other</summary>",
    );
    expect(html).not.toContain('class="claim__ref"');
  });

  it("opens, from there, every value with the paper it comes from, the lowest first", () => {
    const html = table({ attribute: "teff_k", unit: "K", assertions: teff });
    expect(html).toContain('<details class="claim__more">'); // closed until somebody asks
    const items = [...html.matchAll(/<li[^>]*>(.*?)<\/li>/g)].map((m) => words(m[1]));
    expect(items).toEqual([
      "2,520 Ducrot et al. 2020",
      "2,559 Gillon et al. 2017",
      "2,700 Agol et al. 2021",
      "2,700 Aaron et al. 2022",
    ]);
    expect(html).toContain(
      `<a href="${ADS}ducrot" target="_blank" rel="noreferrer noopener">Ducrot et al. 2020</a>`,
    );
  });

  it("still cites the one paper behind all of a source's values, linked when it has an address", () => {
    const one = [
      claim("ps", "1.1", null, "Agol et al. 2021", { source_url: `${ADS}agol` }),
      claim("ps", "1.2", null, "Agol et al. 2021", { source_url: `${ADS}agol` }),
    ];
    const html = table({ assertions: one });
    expect(html).toContain(
      `<div class="claim__ref"><a href="${ADS}agol" target="_blank" rel="noreferrer noopener">Agol et al. 2021</a></div>`,
    );
    expect(html).not.toContain("<details");
    expect(table({ assertions: [claim("ps", "1.1", null, "Agol et al. 2021")] })).toContain(
      '<div class="claim__ref">Agol et al. 2021</div>',
    );
  });

  it("tells two papers of one name apart by their addresses", () => {
    const html = table({
      assertions: [
        claim("ps", "1", null, "Dalal et al. 2024", { source_url: `${ADS}one` }),
        claim("ps", "1", null, "Dalal et al. 2024", { source_url: `${ADS}two` }),
      ],
    });
    expect(html).toContain("<summary>2 references</summary>");
  });

  it("says who gave which verdict", () => {
    const verdict = (value: string, canon: string, ref: string) =>
      claim("ps", value, null, ref, { canonical_disposition: canon });
    const html = table({
      attribute: "disposition",
      kind: "disposition",
      assertions: [
        verdict("TESS Project Candidate", "CANDIDATE", "ExoFOP"),
        verdict("Published Confirmed", "CONFIRMED", "Albrecht et al. 2012"),
        verdict("Published Confirmed", "CONFIRMED", "Agol et al. 2021"),
      ],
    });
    expect(html).toContain(
      "<summary>3 references: Confirmed Albrecht et al. 2012 and 1 other, Candidate ExoFOP</summary>",
    );
  });

  it("calls no limit the lowest or the highest value", () => {
    const html = table({
      assertions: [
        claim("ps", "324", null, "Santerne et al. 2019"),
        claim("ps", "1084", "upper_limit", "Berardo et al. 2019"),
      ],
    });
    expect(html).toContain("<summary>2 references</summary>");
    expect(words(html)).toContain("1,084 upper limit Berardo et al. 2019");
  });
});

/** Kepler-1999 b "3.29 – 4,283" and every ultracool star "2,520 – 5,780": the far ends were a table
    that NASA has replaced, and a default. */
describe("a claim that does not count", () => {
  const mixed = [
    claim("ps", "4282.98", null, "Q1-Q17 DR24 KOI Table", { set_aside: "superseded_table" }),
    claim("ps", "3.29", null, "Q1-Q17 DR25 KOI Table"),
  ];

  it("is no end of the range, and is counted and listed", () => {
    const [ps] = summarize(mixed);
    expect(ps.parts).toEqual([{ qualifier: null, min: 3.29, max: 3.29, count: 1, margin: null }]);
    const html = table({ attribute: "planet_radius_re", unit: "R_earth", assertions: mixed });
    expect(html).toContain('<div class="claim__ref">Q1-Q17 DR25 KOI Table</div>');
    expect(html).toContain("<summary>1 set aside</summary>");
    expect(html).toContain('<li class="is-aside"><span class="claim-list__val">4,282.98</span>');
    expect(words(html)).toContain("Q1-Q17 DR24 KOI Table from a replaced Kepler table");
  });

  it("is shown with the reason, and not in a conflict's colour, when there is nothing else", () => {
    const html = table({
      attribute: "teff_k",
      conflict: true,
      assertions: [claim("nea_toi", "5780", null, null, { set_aside: "tess_default" })],
    });
    expect(html).toContain('<span class="claim__val is-apart">5,780</span>');
    expect(html).toContain("TESS default, not measured");
    expect(html).toContain("5,780 K is the Sun's temperature");
  });

  it("is said to be one even for a reason this page does not know yet", () => {
    const html = table({
      assertions: [claim("koi", "1", null, null, { set_aside: "of_the_future" as SetAside })],
    });
    expect(html).toContain(">set aside</span>");
  });
});

describe("the margins in the table", () => {
  const at = (value: string, ref: string, off: number, source = "ps") =>
    claim(source, value, null, ref, { err_plus: off, err_minus: off });

  it("stand beside the values, in the list of claims and at the resolved value", () => {
    const html = table({
      resolved: 2.2,
      assertions: [
        at("2.1961", "Leleu et al. 2023", 0.0651),
        claim("ps", "1.71", null, "Q1-Q17 DR25 KOI Table", { err_plus: 0.255, err_minus: 0.147 }),
        at("2.2", "Leleu et al. 2023", 0.0651, "pscomppars"),
      ],
    });
    expect(words(html)).toContain("2.1961 ± 0.065 Leleu et al. 2023");
    expect(words(html)).toContain("1.71 +0.26 −0.15 Q1-Q17 DR25 KOI Table");
    expect(html).toContain('<span>2.2</span><span class="margin"> ± 0.065</span></span></td>');
  });

  it("are followed by what they say of a disagreement", () => {
    const tension = {
      sigma: 3.2,
      low: { value: 1.789, err_plus: 0.11, err_minus: 0.08, by: "Berger et al. 2018" },
      high: { value: 2.196, err_plus: 0.065, err_minus: 0.065, by: "Leleu et al. 2023" },
    };
    const html = table({ conflict: true, tension, assertions: [claim("koi", "1.7"), claim("ps", "2.2")] });
    expect(html).toContain(
      '<p class="claims__note">The margins do not explain the gap: 1.789\u00a0+0.11\u00a0−0.08 (Berger et al. 2018) ' +
        "and 2.196\u00a0±\u00a00.065 (Leleu et al. 2023) are 3.2σ apart.</p>",
    );
    // an API from before the margins says nothing of them
    expect(table({ conflict: true, assertions: [claim("koi", "1.7"), claim("ps", "2.2")] })).not.toContain("σ");
  });
});

describe("the table on a phone", () => {
  // there its rows are laid out as grids (theme.css), and browsers then stop calling it a table
  it("says by itself that it is one", () => {
    const html = table({ assertions: [claim("koi", "1")] });
    for (const role of ["table", "rowgroup", "row", "columnheader", "rowheader", "cell"]) {
      expect(html).toContain(`role="${role}"`);
    }
  });
  it("keeps the unit a word of its own in the name of the row", () => {
    expect(table({ assertions: [claim("koi", "1")] })).toContain('Planet mass <div class="claims__unit">');
  });
});

describe("a paper with several values for one thing", () => {
  const said = (...claims: Assertion[]) => severalSolutions([group({ assertions: claims })]);

  it("lists the solutions that fit its data", () => {
    const yee = claim("ps", "3000", null, "Yee et al. 2012");
    expect(said(yee, claim("ps", "550", null, "Yee et al. 2012"))).toBe(true);
    // the composite table repeats the paper's own number
    expect(said(yee, claim("pscomppars", "3000", null, "Yee et al. 2012"))).toBe(false);
    expect(said(yee, claim("ps", "550", null, "Skowron et al. 2015"))).toBe(false);
    expect(said(yee, claim("ps", "550", "upper_limit", "Yee et al. 2012"))).toBe(false);
    expect(said(claim("koi", "1"), claim("koi", "2"))).toBe(false); // nobody is cited
  });
});

describe("qualified numbers", () => {
  it("puts the sign of a limit before the number and leaves a plain value alone", () => {
    expect(fmtQualified(8, "upper_limit")).toBe("< 8");
    expect(fmtQualified(8, "lower_limit")).toBe("> 8");
    expect(fmtQualified(8, "msini")).toBe("8");
    expect(fmtQualified(8, null)).toBe("8");
    expect(fmtQualified(null, "upper_limit")).toBe("—");
  });
  it("explains every kind and nothing else", () => {
    for (const q of ["calculated", "msini", "upper_limit", "lower_limit"] as const) {
      expect(qualifierTitle("planet_mass_me", q)).toBeTruthy();
    }
    expect(qualifierTitle("planet_mass_me", null)).toBeUndefined();
  });
});
