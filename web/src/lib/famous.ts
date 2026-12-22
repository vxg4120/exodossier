import type { FamousPlanet } from "../api/types";
import { planetPath } from "./planetLink";

/** The famous entry a target page shows, matched by the API's path or by name: the route id may
    be the preferred id, a candidate number or any alias, so the name is the fallback. */
export function famousEntry(
  planets: FamousPlanet[],
  routeId: string,
  name: string | null | undefined,
): FamousPlanet | undefined {
  const path = planetPath(routeId);
  const lower = name?.trim().toLowerCase();
  return planets.find(
    (p) => p.path === path || (lower !== undefined && lower !== "" && p.name.toLowerCase() === lower),
  );
}
