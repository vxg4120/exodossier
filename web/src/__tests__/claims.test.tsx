import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import type { Assertion, AttributeGroup, Qualifier } from "../api/types";
import { WhoSaysWhat, summarize } from "../components/WhoSaysWhat";
import { fmtQualified, qualifierTitle } from "../lib/qualifiers";

const claim = (source: string, value: string, qualifier: Qualifier | null = null, ref: string | null = null) =>
  ({
    source,
    value,
    qualifier,
    canonical_disposition: null,
    source_ref: ref,
    observed_at: null,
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
      { qualifier: null, min: 254.3, max: 267, count: 2 },
      { qualifier: "msini", min: 240, max: 289.2, count: 2 },
      { qualifier: "upper_limit", min: 300, max: 300, count: 1 },
    ]);
    expect(ps.count).toBe(5);
  });

  it("reads an answer from before the qualifiers existed as plain values", () => {
    const old = { ...claim("ps", "1.5"), qualifier: undefined } as Assertion;
    expect(summarize([old])[0].parts).toEqual([{ qualifier: null, min: 1.5, max: 1.5, count: 1 }]);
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
