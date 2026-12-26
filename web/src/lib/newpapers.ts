/* The words of the new papers: what a number is called, how far it moved, and what the lists have to
   say in a sentence. The API counts and compares (api/papers.py). */
import type { ChangedNumber, NumberRow, PaperAttribute, PaperNumber, PaperRow, PapersInShort } from "../api/types";
import { attributeLabel } from "./attributes";
import { fmtInt, fmtNum } from "./format";
import { plural } from "./stories";

const UNIT: Record<PaperAttribute, string> = {
  planet_radius_re: "R⊕",
  planet_mass_me: "M⊕",
  period_days: "d",
};

/** "Planet mass (M⊕)", or "Minimum mass (M⊕)" where the tilt of the orbit is not known. */
export function numberLabel(attribute: PaperAttribute, qualifier: NumberRow["qualifier"]): string {
  return `${qualifier === "msini" ? "Minimum mass" : attributeLabel(attribute)} (${UNIT[attribute]})`;
}

/** "+41.7%" or "−67.5%". */
export function changeText(pct: number): string {
  const size = Math.abs(pct).toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  return `${pct < 0 ? "−" : "+"}${size}%`;
}

/** The changes from the largest percent on, as the landing page picks them (api/papers.py). */
export const largestFirst = (rows: ChangedNumber[]): ChangedNumber[] =>
  [...rows].sort((a, b) => Math.abs(b.change_pct) - Math.abs(a.change_pct));

/** What the changes come to. The archive also takes in papers that are years old, so it is not "new
    papers" that moved them all. */
export function changesHeadline({
  changed,
  changed_planets,
}: Pick<PapersInShort, "changed" | "changed_planets">): string {
  if (changed === 0) return "No paper that is new in NASA's archive moved a number by 1% or more.";
  return (
    `Papers new to NASA's archive moved ${plural(changed, "number", "numbers")} of ` +
    `${plural(changed_planets, "planet", "planets")} by 1% or more.`
  );
}

/** How many of them the margins do not explain, as words that lead to those; null for none. */
export function unexplainedWords({
  changed,
  unexplained,
}: Pick<PapersInShort, "changed" | "unexplained">): string | null {
  if (unexplained === 0) return null;
  if (changed === 1) return "The margins do not explain this step";
  return `The margins do not explain ${unexplained === 1 ? "one" : fmtInt(unexplained)} of these steps`;
}

/** "one of 4 solutions, 66.74 to 988.4" */
export const solutionsWords = ({ n, low, high }: NonNullable<PaperNumber["solutions"]>) =>
  `one of ${n} solutions, ${fmtNum(low)} to ${fmtNum(high)}`;

/** When a paper came out, where that was a year or more before the archive had it: "2021-03". Of
    one whose month is not known it is said when it holds for December too. */
export function cameOut({ published, released }: Pick<PaperRow, "published" | "released">): string | null {
  const months = (day: string) => 12 * Number(day.slice(0, 4)) + Number(day.slice(5, 7) || 12);
  return published && months(released) - months(published) >= 12 ? published : null;
}
