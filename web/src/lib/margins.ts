/* How far off a number can be by whoever published it, and what that says of a disagreement. The
   rule is the API's (identity/disagree.py); these are its words and its lines in the charts. */
import type { Assertion, AttributeGroup, Tension } from "../api/types";
import { sourceName } from "./dispositions";
import { fmtNum } from "./format";

type Margins = Pick<Assertion, "err_plus" | "err_minus">;

/** The two digits that a margin is good for: "0.11", "210", "0.000054". */
const twoDigits = (n: number) =>
  Number(n.toPrecision(2)).toLocaleString("en-US", { maximumFractionDigits: 12 });

/** "± 0.11", or "+0.12 −0.09" where the two sides differ; null where nobody says. */
export function fmtMargin({ err_plus, err_minus }: Margins): string | null {
  const [up, down] = [err_plus, err_minus].map((n) => (n ? twoDigits(n) : null));
  if (up !== null && up === down) return `± ${up}`;
  return [up && `+${up}`, down && `−${down}`].filter(Boolean).join(" ") || null;
}

/** What the last of the digits stands for that `fmtNum` prints: tens in "10,170", and tenths from
    100,000 on, where it prints every digit. */
const lastDigit = (n: number) =>
  Math.abs(n) >= 1e5 ? 0.1 : 10 ** (Math.floor(Math.log10(Math.abs(n))) - 3);

/** The margin to print beside a number of four digits: that of the claims it stands for, when they
    agree on one and it is no smaller than what the digits leave out. "21.06 ± 0.000054" would claim
    more than 21.06 says; the list of claims has all the digits, and the margin with them. */
export function marginShown(value: number, claims: Margins[]): string | null {
  const [margin, ...others] = new Set(claims.map(fmtMargin));
  if (!margin || others.length > 0) return null;
  const { err_plus, err_minus } = claims[0];
  return Math.max(err_plus ?? 0, err_minus ?? 0) >= lastDigit(value) / 2 ? margin : null;
}

/** The margin of the value the page shows first. The site picks NASA's composite before the others,
    so where that gives the value, its margin is the one. */
export function resolvedMargin(group: AttributeGroup): string | null {
  const { resolved, resolved_qualifier } = group;
  if (typeof resolved !== "number") return null;
  const same = group.assertions.filter(
    (c) =>
      Number(c.value) === resolved && !c.set_aside && (c.qualifier ?? null) === (resolved_qualifier ?? null),
  );
  const composite = same.filter((c) => c.source === "pscomppars");
  return marginShown(resolved, composite.length > 0 ? composite : same);
}

/* ---- what they say of a disagreement ----------------------------------------------------- */

/** From this many sigma on, the margins do not explain a gap. */
export const SURE = 3;

/** "5.8", or "> 100": beyond that, the number says nothing more. */
export const fmtSigma = (sigma: number) => (sigma > 100 ? "> 100" : sigma.toFixed(1));

function told({ value, by, ...margins }: Tension["low"]): string {
  const shown = marginShown(value, [margins]);
  // a line that breaks inside "0.475 ± 0.04" leaves half a number at its end
  return `${fmtNum(value)}${shown ? ` ${shown}`.replaceAll(" ", "\u00a0") : ""} (${sourceName(by)})`;
}

/** Whether the margins explain a disagreement, and by which two values; null when nobody gave any. A
    value without a margin is not among the two and can lie further out, so a small σ says something
    of these two and nothing of the whole gap. */
export function tensionNote(tension?: Tension | null): string | null {
  if (!tension) return null;
  const { sigma, low, high } = tension;
  const apart = `${told(low)} and ${told(high)} are ${sigma > 100 ? "more than 100" : fmtSigma(sigma)}σ apart`;
  return sigma >= SURE
    ? `The margins do not explain the gap: ${apart}`
    : `Of the values that disagree and have margins, these two fit together least: ${apart}, which their margins can explain`;
}

/* ---- the lines in the charts ------------------------------------------------------------- */

/** The lowest and the highest that a claim allows. A margin given for one side is meant for both. */
export function spanOf(claim: Margins, value: number): [low: number, high: number] {
  const { err_plus: up, err_minus: down } = claim;
  return [value - (down ?? up ?? 0), value + (up ?? down ?? 0)];
}

export const hasMargin = ({ err_plus, err_minus }: Margins) => Boolean(err_plus || err_minus);

/** How much of an axis may be added at either end for the lines to end in the picture: this share of
    it, or as much as the usual claim needs and a bit. */
const WIDER = 0.35;
const USUAL = 1.2;

/** An axis with room for the `spans` of its claims, of which one without a line is as long as its
    value. A line far longer than the others runs out of the picture: it must not squeeze all the
    values into a corner. */
export function withRoom([from, to]: [number, number], spans: [number, number][]): [number, number] {
  const beyond = spans
    .map(([low, high]) => Math.max(from - low, high - to, 0))
    .filter(Number.isFinite) // a lower end below zero, on an axis of logarithms
    .sort((a, b) => a - b);
  const room = Math.max(WIDER * (to - from), USUAL * (beyond[beyond.length >> 1] ?? 0));
  return [
    Math.max(Math.min(from, ...spans.map(([low]) => low)), from - room),
    Math.min(Math.max(to, ...spans.map(([, high]) => high)), to + room),
  ];
}
