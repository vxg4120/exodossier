/* Canonical disposition + provenance-source vocabulary. Colors live in theme.css; this maps a
   value to its class + label so a disposition always reads as glyph + text, never color alone. */

export interface DispositionMeta {
  className: string;
  label: string;
  /** What the word means, for one that needs it. */
  title?: string;
}

const DISPOSITIONS: Record<string, DispositionMeta> = {
  CONFIRMED: { className: "disp-confirmed", label: "Confirmed" },
  KNOWN_PLANET: { className: "disp-known", label: "Known planet" },
  CONTROVERSIAL: {
    className: "disp-ambiguous",
    label: "Controversial",
    title: "NASA lists it as a planet and marks that papers have questioned it",
  },
  CANDIDATE: { className: "disp-candidate", label: "Candidate" },
  AMBIGUOUS: { className: "disp-ambiguous", label: "Ambiguous" },
  FALSE_POSITIVE: { className: "disp-fp", label: "False positive" },
};

export function dispositionMeta(disposition: string | null | undefined): DispositionMeta {
  // in the Overview's words: a dash in a badge says that something is missing, not what
  if (!disposition) return { className: "disp-unknown", label: "No verdict yet" };
  return (
    DISPOSITIONS[disposition.toUpperCase()] ?? { className: "disp-unknown", label: disposition }
  );
}

/** Where a verdict stands in a list of them: from planet to not a planet, unknown words last. */
export function dispositionRank(disposition: string | null | undefined): number {
  const i = Object.keys(DISPOSITIONS).indexOf((disposition ?? "").toUpperCase());
  return i < 0 ? Infinity : i;
}

/* A source as a reader knows it, where its code alone would not say (api/entity_head.py has the
   same names for the server-rendered page). */
const SOURCE_NAMES: Record<string, string> = {
  pscomppars: "NASA Archive, composite table",
  ps: "NASA Archive, per publication",
  nea_toi: "NASA TOI table",
  exofop_toi: "ExoFOP TOI list",
  exofop_ctoi: "ExoFOP CTOI list",
  koi: "Kepler KOI table",
  // the families: who gave an identifier, and whose claims a famous planet has
  nea: "NASA Exoplanet Archive",
  nasa: "NASA Exoplanet Archive",
  exofop: "ExoFOP",
};

export function sourceName(source: string): string {
  return SOURCE_NAMES[source.toLowerCase()] ?? source;
}

/** Provenance source -> left-tick class. exofop_toi/exofop_ctoi share the ExoFOP tick, etc. */
export function sourceClass(source: string): string {
  const s = source.toLowerCase();
  if (s.startsWith("exofop")) return "src-exofop";
  if (s === "nea_toi" || s === "nea") return "src-nea";
  // the archive family on the famous-planets list: the NASA Exoplanet Archive tables together
  if (s === "nasa") return "src-ps";
  if (s === "pscomppars") return "src-pscomppars";
  if (s === "ps") return "src-ps";
  if (s === "koi") return "src-koi";
  return "src-other";
}

/** Ledger run status -> dot class + display label. Total: never throws on an unexpected value. */
export function runStatusMeta(status: string | null | undefined): { className: string; label: string } {
  const map: Record<string, { className: string; label: string }> = {
    ok: { className: "run-ok", label: "ok" },
    error: { className: "run-err", label: "error" },
    skipped_fresh: { className: "run-skip", label: "skipped_fresh" },
  };
  if (!status) return { className: "run-skip", label: "—" };
  return map[status.toLowerCase()] ?? { className: "run-skip", label: status };
}
