/* The Roman Space Telescope's part of the site, in words: dates, durations and the sentences the
   /roman page and a target's Roman panel share. Every number comes from the API (api/roman.py). */
import type { Discovery, RomanCoverage, RomanMilestone, RomanSummary } from "../api/types";
import { fmtDay } from "./stories";
import { fmtInt, fmtNum } from "./format";

/** MAST's page for one file set. The only link form there that lands on the right files; a link
    by position goes through a host that does not answer to browsers. */
export function mastFileHref(fileSet: string): string {
  return `https://mast.stsci.edu/search/ui/#/roman_wfi/results?dataset_id=${encodeURIComponent(fileSet)}&useStore=false`;
}

/** "September 15 to December 20, 2026", "October 10, 2026" for one day, both years when they
    differ. UTC days, as the archive files them. */
export function dateSpan(first: string, last: string): string {
  const a = first.slice(0, 10);
  const b = last.slice(0, 10);
  if (a === b) return fmtDay(b, true);
  return `${fmtDay(a, a.slice(0, 4) !== b.slice(0, 4))} to ${fmtDay(b, true)}`;
}

/** Seconds of exposure in the unit a reader can picture: "54 seconds", "12 minutes", "20.3
    hours". */
export function exposureTime(seconds: number): string {
  if (seconds < 90) return `${Math.round(seconds)} seconds`;
  if (seconds < 5400) return `${Math.round(seconds / 60)} minutes`;
  return `${(seconds / 3600).toFixed(1)} hours`;
}

export function milestoneWhen(m: RomanMilestone): string {
  return m.end === null ? fmtDay(m.start, true) : dateSpan(m.start, m.end);
}

/** The share of a whole as a page prints it: "44%", "0.4%". */
export function share(part: number, whole: number): string {
  if (whole <= 0) return "0%";
  const p = (100 * part) / whole;
  return p > 0 && p < 1 ? `${p.toFixed(1)}%` : `${Math.round(p)}%`;
}

/** The Archive's words for a discovery that no single place made. */
const SHARED_DISCOVERY: Record<string, string> = {
  "Multiple Observatories": "several observatories",
  "Multiple Facilities": "several facilities",
};

/** "Discovered in 2005 by microlensing, credited to OGLE", from whichever of the three are on
    record; null when none is. Not "by OGLE": the Archive credits the place whose observations found
    the planet. The served head says the same (api/entity_head.discovered). */
export function discoveredLine(d: Discovery | null | undefined): string | null {
  if (!d || !(d.facility || d.year || d.method)) return null;
  const credit = d.facility
    ? `credited to ${SHARED_DISCOVERY[d.facility] ?? d.facility}`
    : null;
  if (!(d.year || d.method)) return `Discovery ${credit}`;
  return (
    "Discovered" +
    (d.year ? ` in ${d.year}` : "") +
    (d.method ? ` by ${d.method.toLowerCase()}` : "") +
    (credit ? `, ${credit}` : "")
  );
}

const LY_PER_PC = 3.26156;

/** "1,800 light-years" for a distance in parsecs, three figures. */
export function lightYears(pc: number): string {
  const ly = pc * LY_PER_PC;
  return `${ly >= 100 ? fmtInt(Number(ly.toPrecision(3))) : fmtNum(ly, 3)} light-years`;
}

/** What the panel on a star's page says before the list of files. */
export function coverageSentence(star: string, r: RomanCoverage): string {
  const n = r.n_exposures === 1 ? "one public exposure" : `${fmtInt(r.n_exposures)} public exposures`;
  const time = r.exposure_s ? `, ${exposureTime(r.exposure_s)} in all` : "";
  return `${star} falls inside ${n} by the Nancy Grace Roman Space Telescope, taken ${dateSpan(r.first_at, r.last_at)}${time}.`;
}

/** An observing program by its title and the ID the mission asks to be cited by. */
export function programName(program: number, title: string | null): string {
  return title ? `${title}, ID ${program}` : `ID ${program}`;
}

/** The page's opening finding: how much of the catalog Roman has already looked at. */
export function overlapSentence(s: RomanSummary): string {
  const { stars, stars_imaged } = s.coverage;
  if (stars_imaged === 0) return "None of the stars in this catalog are in a public Roman exposure yet.";
  return `${fmtInt(stars_imaged)} stars in this catalog, ${share(stars_imaged, stars)} of them, are already in Roman's public images.`;
}
