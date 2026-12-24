// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import targets from "../api/fixtures/targets.json";
import type { Assertion, AttributeGroup, TargetDetail } from "../api/types";
import { claimsCsv, csvName, downloadCsv } from "../lib/claimsCsv";

const detail = (id: string) =>
  (targets as unknown as { targets: Record<string, TargetDetail> }).targets[id];
const group = (assertions: Partial<Assertion>[], over: Partial<AttributeGroup> = {}) =>
  ({
    attribute: "planet_radius_re",
    level: "candidate",
    unit: "R_earth",
    kind: "numeric",
    conflict: false,
    resolved: null,
    assertions,
    ...over,
  }) as AttributeGroup;
const lines = (csv: string) => csv.split("\r\n");

describe("the claims as a spreadsheet", () => {
  it("has a line for each claim, with its paper, the paper's address and what kind of number it is", () => {
    const csv = claimsCsv([
      group([
        {
          source: "ps",
          value: "1.12100000",
          source_ref: "Grimm et al. 2018",
          source_url: "https://ui.adsabs.harvard.edu/abs/2018A%26A...613A..68G/abstract",
          observed_at: "2026-12-22T06:14:38+00:00",
          err_plus: 0.032,
          err_minus: 0.0000301,
        },
        { source: "pscomppars", value: "13.9", qualifier: "calculated", observed_at: null },
        { source: "ps", value: "4282.98", set_aside: "superseded_table", observed_at: null },
      ]),
      group([{ source: "koi", value: "CONFIRMED", observed_at: null }], {
        attribute: "disposition",
        kind: "disposition",
        unit: null,
      }),
    ]);
    // Excel reads UTF-8 only behind this mark
    expect(csv.charCodeAt(0)).toBe(0xfeff);
    expect(lines(csv.slice(1))).toEqual([
      "attribute,value,err_plus,err_minus,unit,kind,source,citation,link,retrieved,set_aside",
      "planet_radius_re,1.12100000,0.032,0.0000301,R_earth,value,ps,Grimm et al. 2018,https://ui.adsabs.harvard.edu/abs/2018A%26A...613A..68G/abstract,2026-12-22,",
      "planet_radius_re,13.9,,,R_earth,estimate,pscomppars,,,,",
      "planet_radius_re,4282.98,,,R_earth,value,ps,,,,from a replaced Kepler table",
      "disposition,CONFIRMED,,,,verdict,koi,,,,",
      "",
    ]);
  });

  it("holds all the claims of a planet that has a hundred of them", () => {
    const { attributes } = detail("10589");
    const n = attributes.reduce((sum, g) => sum + g.assertions.length, 0);
    expect(n).toBeGreaterThan(100);
    expect(lines(claimsCsv(attributes))).toHaveLength(n + 2); // the heading, and the last line's end
  });

  it("keeps a comma, a quote and a line break inside their cell", () => {
    const [, row] = lines(claimsCsv([group([{ source: "ps", value: 'a "b", c', observed_at: null }])]));
    expect(row).toBe('planet_radius_re,"a ""b"", c",,,R_earth,value,ps,,,,');
    const broken = claimsCsv([group([{ source: "ps", value: "a\r\nb", observed_at: null }])]);
    expect(broken).toContain('"a\r\nb"');
  });

  it("hands a spreadsheet no formula, and leaves negative numbers alone", () => {
    const value = (text: string) =>
      lines(claimsCsv([group([{ source: "ps", value: text, observed_at: null }])]))[1].split(",")[1];
    for (const text of ["=1+1", "+cmd", "-2+3", "@SUM(A1)", "\t=1"]) {
      expect(value(text)).toBe(`'${text}`);
    }
    for (const text of ["-5.0435", "+1.5", "-1.2e-05", "1e+04", "Published Confirmed"]) {
      expect(value(text)).toBe(text);
    }
  });
});

describe("the file", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("is named after the planet, not after the number a nightly rebuild gives it", () => {
    expect(csvName("TRAPPIST-1 b")).toBe("TRAPPIST-1_b_claims.csv");
    expect(csvName("TOI 2183.01")).toBe("TOI_2183.01_claims.csv");
    expect(csvName('a/b\\c:d*e?f"g<h>i|j')).toBe("a_b_c_d_e_f_g_h_i_j_claims.csv");
  });

  it("is saved under that name, and let go of only once the browser has read it", async () => {
    vi.useFakeTimers();
    const [create, revoke] = [vi.fn((_: Blob) => "blob:claims"), vi.fn()];
    vi.stubGlobal(
      "URL",
      class extends URL {
        static createObjectURL = create;
        static revokeObjectURL = revoke;
      },
    );
    const clicked: [string, string][] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      clicked.push([this.href, this.download]);
    });
    downloadCsv("TRAPPIST-1_b_claims.csv", "a,b\r\n");
    expect(clicked).toEqual([["blob:claims", "TRAPPIST-1_b_claims.csv"]]);
    expect(create.mock.calls[0][0].type).toBe("text/csv;charset=utf-8");
    expect(revoke).not.toHaveBeenCalled();
    vi.runAllTimers();
    expect(revoke).toHaveBeenCalledWith("blob:claims");
  });
});
