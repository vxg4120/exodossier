/* What a number is when its source did not simply measure it, in reader words. The dossier, the
   claims table, the famous list and the Overview all take it from here, so an estimate or a limit
   is never told as a measurement in one place and an estimate in another. The server-rendered
   page says the same things in sentences (api/entity_head.py). */
import type { Qualifier } from "../api/types";
import { DASH, fmtNum } from "./format";

/* the Archive's composite table fills a missing radius from the mass and a missing mass from the
   radius; nothing else in the graph is estimated. For more than half of the radii the mass is only
   a minimum. */
const BASIS: Record<string, string> = {
  planet_radius_re: "mass, or from its minimum mass where only that is known",
  planet_mass_me: "radius",
};

const SIGN: Partial<Record<Qualifier, string>> = { upper_limit: "< ", lower_limit: "> " };

/** The number as printed, with the sign a limit needs in front of it: "146.5", "< 3.2". */
export function fmtQualified(value: number | null | undefined, qualifier?: Qualifier | null): string {
  if (value === null || value === undefined) return DASH;
  return `${(qualifier && SIGN[qualifier]) ?? ""}${fmtNum(value)}`;
}

/** The word set beside the number: "estimate", "minimum". None for a plain value, and none for a
    limit, whose sign already says it. */
export function qualifierTag(qualifier?: Qualifier | null): string | null {
  if (qualifier === "calculated") return "estimate";
  if (qualifier === "msini") return "minimum";
  return null;
}

const KIND: Record<Qualifier, string> = {
  calculated: "estimate",
  msini: "minimum",
  upper_limit: "upper limit",
  lower_limit: "lower limit",
};

/** What kind of number it is, spelled out where a sign or a bare value would not say it (the list
    of claims and the spreadsheet). */
export function kindWord(qualifier?: Qualifier | null): string {
  return qualifier ? KIND[qualifier] : "measurement";
}

/** The whole explanation, for a tooltip; undefined for a plain value. */
export function qualifierTitle(attribute: string, qualifier?: Qualifier | null): string | undefined {
  switch (qualifier) {
    case "calculated":
      return (
        `Not measured: the NASA Exoplanet Archive estimated it` +
        `${BASIS[attribute] ? ` from the planet's ${BASIS[attribute]}` : ""}`
      );
    case "msini":
      return "A minimum: the tilt of the orbit is unknown, so the planet weighs this much or more";
    case "upper_limit":
      return "An upper limit: the true value is lower than this";
    case "lower_limit":
      return "A lower limit: the true value is higher than this";
    default:
      return undefined;
  }
}
