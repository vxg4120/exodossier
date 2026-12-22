/* Conflict-tab metadata — shared by the Overview cards and the Conflicts browser so labels,
   headlines and stats keys never drift. */

import type { ConflictType, Stats } from "../api/types";

export interface ConflictTab {
  key: ConflictType;
  tabLabel: string;
  cardLabel: string;
  cardSub: string;
  headline: string;
  statsKey: keyof Stats["conflicts"];
}

export const CONFLICT_TABS: ConflictTab[] = [
  {
    key: "disposition",
    tabLabel: "Disposition",
    cardLabel: "Disposition conflicts",
    cardSub: "is it even a planet?",
    statsKey: "disposition",
    headline:
      "Candidates that the catalogs judge differently: a planet (confirmed or known), " +
      "controversial, ambiguous, a candidate or a false positive. The dramatic kind, a FALSE " +
      "POSITIVE in one catalog and a CONFIRMED or KNOWN PLANET in another, is listed first. Most " +
      "of the rest are planets that NASA's tables confirm and a candidate list still has as a " +
      "candidate. Disagreements are data, not errors; this surfaces them, it does not adjudicate.",
  },
  {
    key: "radius",
    tabLabel: "Planet radius",
    cardLabel: "Radius conflicts",
    cardSub: "can turn rocky into sub-Neptune",
    statsKey: "radius",
    headline:
      "The same planet, its radius more than 10% apart between sources, the widest gap first. At " +
      "the top are fits that went wrong in automatic catalogs: one gives Kepler-444 e, half the " +
      "size of Earth, 86.5 Earth radii. In about half of the list the gap is the star's: a transit " +
      "measures the planet against its star, and the sources give the star different sizes.",
  },
  {
    key: "teff",
    tabLabel: "Host Teff",
    cardLabel: "Host Teff conflicts",
    cardSub: "can flip the habitable zone",
    statsKey: "teff",
    headline:
      "Host stars whose effective temperature disagrees by more than 5% across catalogs. Kane 2014: " +
      "a ~5% Teff error shifts the habitable-zone boundary ~10%, so HZ membership can depend on which " +
      "catalog you trust. The 5,780 K that the TESS lists give a star nobody measured does not count. " +
      "Each row deep-links to a planet of that host.",
  },
];

export function toConflictTab(raw: string | null): ConflictType {
  if (raw === "radius" || raw === "teff") return raw;
  return "disposition";
}

/** The planet side of a dramatic row, in upper case. The dramatic kind pairs a FALSE POSITIVE
    with a CONFIRMED or a KNOWN PLANET claim, and the two are separate values in the taxonomy, so
    a row names the one its sources actually make: CONFIRMED when any source says so, otherwise
    KNOWN PLANET. A row without its dispositions names both. */
export function dramaticCounterpart(dispositions: string[] | undefined): string {
  if (dispositions?.includes("CONFIRMED")) return "CONFIRMED";
  if (dispositions?.includes("KNOWN_PLANET")) return "KNOWN PLANET";
  return "CONFIRMED or KNOWN PLANET";
}
