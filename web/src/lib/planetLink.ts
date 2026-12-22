/** What a row of the API says of the planet it names. */
export interface PlanetIds {
  preferred_id?: string | null;
  candidate_id?: number | null;
}

/** The address of a planet's page. Every link to one is built here (planetlink.test.tsx holds the
    views to that).

    `preferred_id`, the planet's own name or catalog number, opens the same page for as long as the
    planet is in the catalogs. The number of its row does not: the nightly rebuild counts the rows
    again. So an older API, which does not send a preferred_id yet, gets a link by name first. A row
    whose preferred_id is null has none, because its name opens another planet: there the number is
    the better one of the two. */
export function planetPath(planet: string | PlanetIds, name?: string | null): string {
  if (typeof planet === "string") return `/target/${encodeURIComponent(planet)}`;
  const { preferred_id: lasting, candidate_id: row } = planet;
  const ident = lasting ?? (lasting === null ? (row ?? name) : name || row);
  return `/target/${encodeURIComponent(String(ident))}`;
}
