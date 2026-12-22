/* A planet's own pages at the archives, from the identifiers its dossier already has. */
import type { TargetDetail } from "../api/types";

export interface ArchiveLink {
  site: string;
  /** What the page there is about, as that archive writes it. */
  what: string;
  href: string;
}

/** NASA's page, by the planet's name or else by the TOI or KOI number (all three open the page of
    its system, so one link is enough), and ExoFOP's page of the star, which goes by TIC number. An
    entry only ExoFOP's community list has gets no NASA link: NASA does not know its number. */
export function archiveLinks({ candidate, star, identifiers }: TargetDetail): ArchiveLink[] {
  const idOf = (type: string) =>
    identifiers.find((i) => i.owner === "candidate" && i.id_type === type)?.id_value;
  const toi = idOf("toi");
  const what = idOf("name") ? candidate.name : toi ? `TOI-${toi}` : idOf("koi");
  const links: ArchiveLink[] = [];
  if (what) {
    links.push({
      site: "NASA Exoplanet Archive",
      what,
      href: `https://exoplanetarchive.ipac.caltech.edu/overview/${encodeURIComponent(what)}`,
    });
  }
  if (star.tic_id) {
    links.push({
      site: "ExoFOP",
      what: `TIC ${star.tic_id}`,
      href: `https://exofop.ipac.caltech.edu/tess/target.php?id=${encodeURIComponent(star.tic_id)}`,
    });
  }
  return links;
}
