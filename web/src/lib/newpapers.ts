/* The words of the new papers: what a number is called, how far it moved, and what the lists have to
   say in a sentence. The API counts and compares (api/papers.py). */
import type { ChangedNumber, FirstNumber, PaperAttribute, PapersInShort } from "../api/types";
import { attributeLabel } from "./attributes";
import { fmtInt } from "./format";
import { plural } from "./stories";

const UNIT: Record<PaperAttribute, string> = {
  planet_radius_re: "R⊕",
  planet_mass_me: "M⊕",
  period_days: "d",
};

/** "Planet mass (M⊕)", or "Minimum mass (M⊕)" where the tilt of the orbit is not known. */
export function numberLabel(attribute: PaperAttribute, qualifier: FirstNumber["qualifier"]): string {
  return `${qualifier === "msini" ? "Minimum mass" : attributeLabel(attribute)} (${UNIT[attribute]})`;
}

/** "+41.7%" or "−67.5%". */
export function changeText(pct: number): string {
  const size = Math.abs(pct).toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  return `${pct < 0 ? "−" : "+"}${size}%`;
}

/** The changes from the largest on. A step down to a third counts like one up to three times. */
export function largestFirst(rows: ChangedNumber[]): ChangedNumber[] {
  const step = (r: ChangedNumber) => Math.abs(Math.log(r.value / r.before.value));
  return [...rows].sort((a, b) => step(b) - step(a));
}

/** What the changes come to. */
export function changesHeadline({
  changed,
  changed_planets,
  unexplained,
}: Pick<PapersInShort, "changed" | "changed_planets" | "unexplained">): string {
  if (changed === 0) return "No new paper moved a number of a known planet by 1% or more.";
  const moved =
    `New papers moved ${plural(changed, "number", "numbers")} of ` +
    `${plural(changed_planets, "known planet", "known planets")} by 1% or more.`;
  if (unexplained === 0) return moved;
  return `${moved} ${unexplained === 1 ? "One step is" : `${fmtInt(unexplained)} steps are`} larger than the margins explain.`;
}
