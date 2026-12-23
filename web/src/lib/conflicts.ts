/* Conflict-tab metadata — shared by the Overview cards and the Conflicts browser so labels,
   headlines and stats keys never drift. */

import type { ConflictType, Stats } from "../api/types";

export interface ConflictTab {
  key: ConflictType;
  tabLabel: string;
  cardLabel: string;
  cardSub: string;
  /** what the list holds, and what helps to read it */
  headline: string;
  more: string;
  statsKey: keyof Stats["conflicts"];
  /** what one row is, and what several are */
  row: [one: string, many: string];
  /** the unit of the range; the dispositions have none */
  unit?: string;
}

/** In tab order; the first is the one a plain /conflicts opens. */
export const CONFLICT_TABS: ConflictTab[] = [
  {
    key: "disposition",
    tabLabel: "Disposition",
    cardLabel: "Disposition conflicts",
    cardSub: "is it even a planet?",
    statsKey: "disposition",
    headline:
      "Candidates that the catalogs judge differently: a planet (confirmed or known), " +
      "controversial, ambiguous, a candidate or a false positive.",
    more:
      "The dramatic kind, a FALSE POSITIVE in one catalog and a CONFIRMED or KNOWN PLANET in " +
      "another, is listed first. Most of the rest are planets that NASA's tables confirm and a " +
      "candidate list still has as a candidate. Disagreements are data, not errors; this surfaces " +
      "them, it does not adjudicate.",
    row: ["candidate", "candidates"],
  },
  {
    key: "radius",
    tabLabel: "Planet radius",
    cardLabel: "Radius conflicts",
    cardSub: "can turn rocky into sub-Neptune",
    statsKey: "radius",
    headline:
      "The same planet, its radius more than 10% apart between sources, the widest gap first.",
    more:
      "At the top are fits that went wrong in automatic catalogs: one gives Kepler-444 e, half the " +
      "size of Earth, 86.5 Earth radii. Often the gap is the star's: a transit measures the planet " +
      "against its star, and the sources give the star different sizes.",
    row: ["planet", "planets"],
    unit: "R⊕",
  },
  {
    key: "period",
    tabLabel: "Period",
    cardLabel: "Period conflicts",
    cardSub: "can point a telescope at the wrong night",
    statsKey: "period",
    headline:
      "The same planet, its orbital period more than 1% apart between sources, the widest gap first.",
    more:
      "A wrong period points a telescope at the wrong night. Where the longest is a whole number " +
      "of the shortest, the row says so (8 times): TESS lists such a multiple when it saw too few " +
      "transits to tell. Most of the others take years to go round their star, and a later paper " +
      "that had watched for longer gave another period.",
    row: ["planet", "planets"],
    unit: "days",
  },
  {
    key: "teff",
    tabLabel: "Host Teff",
    cardLabel: "Host Teff conflicts",
    cardSub: "can flip the habitable zone",
    statsKey: "teff",
    headline:
      "The same host star, its effective temperature (Teff) more than 5% apart between sources, the " +
      "widest gap first.",
    more:
      "The temperature sets where the star's habitable zone lies: 5% on it moves the edge of the " +
      "zone by about 10% (Kane 2014), so a planet can be inside it by one catalog and outside it " +
      "by another. The 5,780 K that the TESS lists fill in for a star they have no temperature for " +
      "does not count. " +
      "Each row opens a planet of that star.",
    row: ["host star", "host stars"],
    unit: "K",
  },
];

/** The planet side of a dramatic row, in upper case. The dramatic kind pairs a FALSE POSITIVE
    with a CONFIRMED or a KNOWN PLANET claim, and the two are separate values in the taxonomy, so
    a row names the one its sources actually make: CONFIRMED when any source says so, otherwise
    KNOWN PLANET. A row without its dispositions names both. */
export function dramaticCounterpart(dispositions: string[] | undefined): string {
  if (dispositions?.includes("CONFIRMED")) return "CONFIRMED";
  if (dispositions?.includes("KNOWN_PLANET")) return "KNOWN PLANET";
  return "CONFIRMED or KNOWN PLANET";
}
