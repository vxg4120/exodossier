/* A catalog whose period is a whole multiple of the resolved one, or a whole part of it. Printed
   side by side, 1,134.67 and 141.83 days look like an error; 8 times is the usual way to misread a
   planet that was seen crossing its star only now and then. */
import type { Assertion } from "../api/types";
import { claimNumber } from "./claims";

/* How far the ratio may lie from a whole number. It is half a percent at twice the period; a share
   of the ratio would grow with it, and from 40 times up take in every other number there is. The
   multiples in the graph all lie within 0.004. */
const TOLERANCE = 0.01;
const MOST = 60;

const PART: Record<number, string> = { 2: "half", 3: "a third of", 4: "a quarter of" };

/** What to say of the period a catalog lists for a planet, or null when it is no multiple. */
export function periodNote(catalog: "TESS" | "Kepler", listed: number, resolved: number): string | null {
  if (!(listed > 0 && resolved > 0)) return null;
  const ratio = listed > resolved ? listed / resolved : resolved / listed;
  const n = Math.round(ratio);
  if (n < 2 || n > MOST || Math.abs(ratio - n) > TOLERANCE) return null;
  if (listed < resolved) {
    return `${catalog} lists ${PART[n] ?? `1/${n} of`} this period: the same transits can fit both`;
  }
  const times = `${catalog} lists ${n === 2 ? "twice" : `${n} times`} this period`;
  // TESS watches most of the sky for a month at a time; Kepler looked at one field for four years
  return catalog === "TESS"
    ? `${times}: it probably saw too few transits to tell`
    : `${times}: the same transits can fit both`;
}

/** The notes for a planet's period claims, one a catalog at most. The TOI lists speak for TESS, and
    so do the Archive's rows that cite ExoFOP: for some planets the list's period is only there. */
export function periodNotes(claims: Assertion[], resolved: number | string | null): string[] {
  if (typeof resolved !== "number") return [];
  const notes = new Map<string, string>();
  for (const c of claims) {
    const tess = c.source === "exofop_toi" || c.source === "nea_toi" || c.source_ref === "ExoFOP";
    const catalog = tess ? "TESS" : c.source === "koi" ? "Kepler" : null;
    const listed = claimNumber(c);
    if (catalog === null || listed === null || c.qualifier || c.set_aside || notes.has(catalog)) continue;
    const note = periodNote(catalog, listed, resolved);
    if (note) notes.set(catalog, note);
  }
  return [...notes.values()];
}
