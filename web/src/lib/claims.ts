/* What can be said of several claims at once: who stands behind them, in what order they are read,
   and which of them are shown and do not count. The claims table, its drawing, the spreadsheet and
   the badge at the top of a planet's page all take it from here. */
import type { Assertion, AttributeGroup, Qualifier, SetAside } from "../api/types";
import { unitWords } from "./attributes";
import { dispositionMeta, dispositionRank } from "./dispositions";
import { fmtExact, fmtNum } from "./format";
import { fmtMargin } from "./margins";
import { kindWord } from "./qualifiers";

/* ---- claims that do not count ------------------------------------------------------------ */

interface Reason {
  /** A few words to stand beside the claim. */
  words: string;
  /** All of it, for a tooltip. */
  why: string;
}

const SET_ASIDE: Record<SetAside, Reason> = {
  tess_default: {
    words: "TESS default, not measured",
    why: "5,780 K is the Sun's temperature. TESS fills it in for a star it has no temperature for",
  },
  superseded_table: {
    words: "from a replaced Kepler table",
    why: "Copied from a Kepler table that NASA has replaced with a newer one",
  },
  larger_than_sun: {
    words: "larger than the Sun",
    why: "No planet is this large: the fit failed, or the dip is another star's",
  },
  solution_label: {
    words: "labels these values, not the planet",
    why: "NASA labels every set of values it publishes; its verdict on the planet is another row",
  },
  community_report: {
    words: "as reported, not a verdict",
    why: "The community list holds signals as its members reported them, and another list says more of this one",
  },
};

/** Why a claim is set aside, in words; for a reason this page does not know yet, only that it is. */
export function setAsideReason(reason: SetAside): Reason {
  return SET_ASIDE[reason] ?? { words: "set aside", why: "This claim does not count as a disagreement" };
}

/** The claims a source is summed up by: the ones that count, or all of them when none does. */
export function leading(claims: Assertion[]): Assertion[] {
  const counted = claims.filter((c) => !c.set_aside);
  return counted.length > 0 ? counted : claims;
}

/* ---- numbers and their order ------------------------------------------------------------- */

/** The number a claim gives; null for a verdict. */
export function claimNumber(claim: Assertion): number | null {
  const n = claim.value ? Number(claim.value) : NaN;
  return Number.isFinite(n) ? n : null;
}

/** Whether a number only bounds the true one: "less than 12", "more than 3". */
export const isLimit = (kind?: Qualifier | null) => kind === "upper_limit" || kind === "lower_limit";

/** What several numbers span, for whoever is told of a picture: "from 13.1 to 13.22 Earth masses, and
    1 upper limit". The highest of the limits is no highest value, so they are counted beside it. */
export function rangeInWords(claims: Assertion[], unit: string | null): string {
  const said = (of: Assertion[]) => {
    const numbers = of.map(claimNumber).filter((n) => n !== null);
    const [lo, hi] = [Math.min(...numbers), Math.max(...numbers)].map((n) => fmtNum(n));
    return lo === hi ? `${lo}${unitWords(unit)}` : `from ${lo} to ${hi}${unitWords(unit)}`;
  };
  const values = claims.filter((c) => !isLimit(c.qualifier));
  const limits = (["upper_limit", "lower_limit"] as const).flatMap((kind) => {
    const of = claims.filter((c) => c.qualifier === kind);
    const words = `${of.length} ${kindWord(kind)}${of.length === 1 ? "" : "s"}`;
    return of.length === 0 ? [] : [values.length > 0 ? words : `${words}, ${said(of)}`];
  });
  return [...(values.length > 0 ? [said(values)] : []), ...limits].join(", and ");
}

/** The citation behind a claim. "Calculated Value" is NASA's word for an estimate, which the kind
    of the claim already says. */
export function cited(claim: Assertion): string | null {
  return claim.source_ref && claim.source_ref !== "Calculated Value" ? claim.source_ref : null;
}

/** A claim on one line, for a tooltip: "1.875 ± 0.029 R⊕, Bourrier et al. 2018 (estimate)". */
export function claimLine(claim: Assertion, unit: string | null): string {
  const notes = [
    claim.qualifier ? kindWord(claim.qualifier) : null,
    claim.set_aside ? setAsideReason(claim.set_aside).words : null,
  ].filter(Boolean);
  const margin = fmtMargin(claim);
  return (
    `${fmtExact(claim.value)}${margin ? ` ${margin}` : ""}${unit ? ` ${unit}` : ""}, ` +
    `${cited(claim) ?? claim.source}` +
    (notes.length > 0 ? ` (${notes.join(", ")})` : "")
  );
}

const year = (ref: string) => Number(/(\d{4})\D*$/.exec(ref)?.[1] ?? Infinity);

/** The earliest paper first; what has no year (a table, a catalog) after the papers. */
function byReference(a: Assertion, b: Assertion): number {
  const [x, y] = [cited(a) ?? "", cited(b) ?? ""];
  // not a difference: two of them without a year would give NaN
  if (year(x) !== year(y)) return year(x) < year(y) ? -1 : 1;
  return x.localeCompare(y) || (a.source_url ?? "").localeCompare(b.source_url ?? "");
}

/** Claims as a list shows them: numbers from the lowest up, verdicts from planet to false
    positive. The API gives equal ones in no order, so the reference decides between them. */
export function inOrder(claims: Assertion[]): Assertion[] {
  const rank = (c: Assertion) => claimNumber(c) ?? dispositionRank(c.canonical_disposition);
  return [...claims].sort((a, b) => {
    const [x, y] = [rank(a), rank(b)];
    return x === y ? byReference(a, b) : x < y ? -1 : 1;
  });
}

/* ---- who stands behind them -------------------------------------------------------------- */

/** One claim for each reference behind several, the earliest first. Two papers can share a name
    (there are two "Dalal et al. 2024"); their addresses tell them apart. */
export function references(claims: Assertion[]): Assertion[] {
  const seen = new Map<string, Assertion>();
  for (const c of claims) if (cited(c)) seen.set(`${c.source_ref} ${c.source_url ?? ""}`, c);
  return [...seen.values()].sort(byReference);
}

/** Who said it: the reference, or the earliest of several and how many others said the same. */
function credit(claims: Assertion[]): string {
  const [first, ...others] = references(claims);
  if (!first) return "uncited";
  const more = others.length === 0 ? "" : ` and ${others.length} other${others.length === 1 ? "" : "s"}`;
  return `${cited(first)}${more}`;
}

/** Who gave the lowest and the highest of several numbers, or each of several verdicts. Null when
    they all say the same, and when they are of several kinds: the lowest limit is no lowest value. */
function ends(claims: Assertion[]): string | null {
  const numbers = claims.map(claimNumber).filter((n) => n !== null);
  if (numbers.length > 0) {
    if (new Set(claims.map((c) => c.qualifier ?? null)).size > 1) return null;
    const [lo, hi] = [Math.min(...numbers), Math.max(...numbers)];
    if (fmtNum(lo) === fmtNum(hi)) return null;
    const by = (n: number) => credit(claims.filter((c) => claimNumber(c) === n));
    return `lowest ${by(lo)}, highest ${by(hi)}`;
  }
  const verdicts = [...new Set(claims.map((c) => c.canonical_disposition))]
    .filter((d) => d !== null)
    .sort((a, b) => dispositionRank(a) - dispositionRank(b));
  const unknown = claims.filter((c) => c.canonical_disposition === null).length;
  if (verdicts.length + (unknown > 0 ? 1 : 0) < 2) return null;
  const said = verdicts.map(
    (d) => `${dispositionMeta(d).label} ${credit(claims.filter((c) => c.canonical_disposition === d))}`,
  );
  return [...said, ...(unknown > 0 ? [`${unknown} with another label`] : [])].join(", ");
}

/** The line that opens the list of a source's claims, or null when the cell already shows them all.
    It never credits one paper with a range that others made: it says how many references there are
    and whose the ends are. */
export function listLine(claims: Assertion[]): string | null {
  const lead = leading(claims);
  const aside = claims.length - lead.length;
  const n = references(lead).length;
  const parts: string[] = [];
  if (n > 1) {
    const whose = ends(lead);
    parts.push(`${n} references${whose ? `: ${whose}` : ""}`);
  } else if (lead.length > 2) {
    parts.push(`${lead.length} values`);
  }
  if (aside > 0) parts.push(`${aside} set aside`);
  return parts.length > 0 ? parts.join(" · ") : null;
}

/** Whether one paper gives several values for the same thing: the solutions that fit its data. */
export function severalSolutions(attributes: AttributeGroup[]): boolean {
  return attributes.some((g) => {
    const given = new Map<string, number>();
    return g.assertions.some((c) => {
      const [ref, n] = [cited(c), claimNumber(c)];
      if (!ref || n === null || c.qualifier || c.set_aside) return false;
      const key = `${ref} ${c.source_url ?? ""}`;
      const first = given.get(key) ?? n;
      given.set(key, first);
      return n !== first;
    });
  });
}

/** The source of every claim about a planet and its star, when there is only one. */
export function onlySource(attributes: AttributeGroup[]): string | null {
  const sources = new Set(attributes.flatMap((g) => g.assertions.map((a) => a.source)));
  return sources.size === 1 ? [...sources][0] : null;
}
