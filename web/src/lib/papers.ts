/* A planet's numbers by the year their papers came out: what "Paper by paper" on its page draws. */
import type { Assertion, AttributeGroup } from "../api/types";
import { cited, claimNumber } from "./claims";
import { fmtNum } from "./format";
import { withRoom } from "./margins";

/** The year a claim's paper came out. The code of a paper at ADS, and at SciX, its successor, begins
    with it ("2019AJ....158..138S"); a citation that leads elsewhere ends with it. Null for a table
    that names no year. */
export function paperYear(claim: Assertion): number | null {
  const found =
    /\/abs\/((?:19|20)\d\d)[^/]{10,}/.exec(claim.source_url ?? "") ??
    /\b((?:19|20)\d\d)\D*$/.exec(cited(claim) ?? "");
  return found ? Number(found[1]) : null;
}

export interface PaperValue {
  claim: Assertion;
  value: number;
  year: number;
}

/** What papers give for an attribute, the earliest first. NASA's composite table repeats a paper's
    value under the paper's name, and that is one paper saying one thing. A 0 means unknown: a
    size, a mass, a period or a temperature is more than that. */
export function byPaper(group: AttributeGroup): PaperValue[] {
  const seen = new Set<string>();
  const values = group.assertions.flatMap((claim) => {
    const [value, year] = [claimNumber(claim), paperYear(claim)];
    if (value === null || value <= 0 || year === null || claim.set_aside) return [];
    const said = [claim.source_ref, claim.source_url, value, claim.qualifier].join(" ");
    if (seen.has(said)) return [];
    seen.add(said);
    return [{ claim, value, year }];
  });
  return values.sort((a, b) => a.year - b.year || a.value - b.value);
}

export interface History {
  group: AttributeGroup;
  values: PaperValue[];
}

/** What a reader follows through the years, the planet's numbers first. Not a transit's depth and
    length, of which every instrument sees its own, and not its epoch: each paper names another. The
    size of an orbit follows from the period, so it is drawn only for a planet whose period is not. */
const FOLLOWED = [
  "planet_radius_re",
  "planet_mass_me",
  "period_days",
  "semi_major_axis_au",
  "teff_k",
  "rstar_rsun",
  "mstar_msun",
];
const YEARS = 3;
/** When the values differ by less than this share of the largest, nothing moved. */
const MOVED = 0.01;

/** The attributes with a history: papers of three different years or more, and a number that moved. */
export function histories(attributes: AttributeGroup[]): History[] {
  const found = FOLLOWED.flatMap((attribute) => {
    const group = attributes.find((g) => g.attribute === attribute);
    if (!group) return [];
    const values = byPaper(group);
    if (new Set(values.map((v) => v.year)).size < YEARS) return [];
    const numbers = values.map((v) => v.value);
    const high = Math.max(...numbers);
    return high - Math.min(...numbers) < MOVED * high ? [] : [{ group, values }];
  });
  const has = (attribute: string) => found.some((h) => h.group.attribute === attribute);
  return found.filter((h) => h.group.attribute !== "semi_major_axis_au" || !has("period_days"));
}

/* ---- axes -------------------------------------------------------------------------------- */

export interface Tick {
  value: number;
  text: string;
}
export interface Axis {
  /** Where a value stands: 0 at the low end of the axis, 1 at the high one. */
  at: (value: number) => number;
  ticks: Tick[];
  log: boolean;
}

/** The multiples of 1, 2 or 5 times a power of ten in a range: the coarsest that are three or more. */
function roundNumbers(from: number, to: number): { step: number; at: number[] } {
  let pow = 10 ** Math.ceil(Math.log10(to - from));
  for (;;) {
    for (const f of [5, 2, 1]) {
      const step = f * pow;
      const [first, last] = [Math.ceil(from / step - 1e-9), Math.floor(to / step + 1e-9)];
      if (last - first >= 2) {
        return { step, at: Array.from({ length: last - first + 1 }, (_, i) => (first + i) * step) };
      }
    }
    pow /= 10;
  }
}

/** The axis is never shorter than this share of the largest value, so that a difference of 1% does
    not fill the picture (the claims table draws by the same rule). */
const SHORTEST = 0.1;

/** An axis for positive numbers, in logarithms when they span more than a factor of ten, with room
    for the `spans` of their margins (lib/margins.ts). */
export function valueAxis(numbers: number[], spans: [number, number][] = []): Axis {
  const [min, max] = [Math.min(...numbers), Math.max(...numbers)];
  if (min > 0 && max / min > 10) {
    const [from, to] = withRoom(
      [Math.log10(min) - 0.08, Math.log10(max) + 0.08],
      spans.map(([low, high]) => [low > 0 ? Math.log10(low) : -Infinity, Math.log10(high)]),
    );
    const decades = Array.from({ length: Math.ceil(to) - Math.floor(from) + 1 }, (_, i) => Math.floor(from) + i);
    const every = (of: number[]) =>
      decades.flatMap((d) => of.map((f) => f * 10 ** d)).filter((v) => Math.log10(v) >= from && Math.log10(v) <= to);
    const fine = every([1, 2, 5]);
    const ticks = (fine.length <= 5 ? fine : every([1])).map((value) => ({ value, text: fmtNum(value) }));
    return { at: (v) => (v > 0 ? (Math.log10(v) - from) / (to - from) : -Infinity), ticks, log: true };
  }
  const half = 0.58 * Math.max(max - min, SHORTEST * max);
  const mid = (min + max) / 2;
  const [low, to] = withRoom([mid - half, mid + half], spans);
  const from = Math.max(low, 0);
  const { step, at } = roundNumbers(from, to);
  const digits = Math.max(0, -Math.floor(Math.log10(step) + 1e-9));
  const places = { minimumFractionDigits: digits, maximumFractionDigits: digits };
  const ticks = at.map((value) => ({ value, text: value.toLocaleString("en-US", places) }));
  return { at: (v) => (v - from) / (to - from), ticks, log: false };
}

/** The years to write under an axis from `from` to `to`: both ends, and round ones between them
    that keep `gap` years' distance from the ends and from each other. */
export function yearTicks(from: number, to: number, gap: number): number[] {
  const step = [1, 2, 5, 10, 20].find((s) => s >= gap) ?? 50;
  const between: number[] = [];
  for (let y = Math.ceil((from + gap) / step) * step; y <= to - gap; y += step) between.push(y);
  return [from, ...between, to];
}
