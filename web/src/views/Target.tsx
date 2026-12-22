import { useMemo, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import { getFamousPlanets, getTarget } from "../api/client";
import type { FamousPlanet, Identifier, Sibling, TargetDetail } from "../api/types";
import { useApi } from "../hooks/useApi";
import { DASH } from "../lib/format";
import { dispositionMeta } from "../lib/dispositions";
import { famousEntry } from "../lib/famous";
import { discoveredLine, lightYears } from "../lib/roman";
import { Panel } from "../components/Panel";
import { DispositionBadge } from "../components/DispositionBadge";
import { Qualified } from "../components/Qualified";
import { RomanPanel } from "../components/RomanPanel";
import { SourceBadge } from "../components/SourceBadge";
import { WhoSaysWhat } from "../components/WhoSaysWhat";
import { Async } from "../components/States";
import { useDocumentTitle } from "../seo";

function groupBySource(ids: Identifier[]): [string, Identifier[]][] {
  const map = new Map<string, Identifier[]>();
  for (const it of ids) {
    const arr = map.get(it.source) ?? [];
    arr.push(it);
    map.set(it.source, arr);
  }
  return Array.from(map.entries());
}

/** "6 confirmed" / "3 confirmed · 2 candidate · 1 false positive" — the siblings summarized by
    their own dispositions, so a system of confirmed planets is never labeled "candidates". */
function siblingSummary(siblings: Sibling[]): string {
  const counts = new Map<string, number>();
  for (const s of siblings) {
    const label = s.disposition ? dispositionMeta(s.disposition).label.toLowerCase() : "undispositioned";
    counts.set(label, (counts.get(label) ?? 0) + 1);
  }
  return Array.from(counts.entries())
    .map(([label, n]) => `${n} ${label}`)
    .join(" · ");
}

/** The Follow-up hand-off for a candidate's host. The forecaster's warning says the catalogs
    disagree on disposition, so the flag travels only with a disposition conflict, never with a
    disagreement on radius or another attribute. Exported for its unit test. */
export function followupHref(
  star: { ra_deg: number; dec_deg: number; name: string },
  conflictAttributes: string[],
): string {
  const flag = conflictAttributes.includes("disposition") ? "&conflict=1" : "";
  return `/followup?ra=${star.ra_deg}&dec=${star.dec_deg}&name=${encodeURIComponent(star.name)}${flag}`;
}

export function Target() {
  const { id = "" } = useParams<{ id: string }>();
  const detail = useApi<TargetDetail>(() => getTarget(id), [id]);
  // only for the link back to /planets: a failed or slow list leaves the dossier as it was
  const famous = useApi(() => getFamousPlanets(), []);

  return (
    <div className="view fadein">
      <Async state={detail} loadingLabel="Resolving target" loadingRows={10}>
        {(t) => (
          <TargetCard
            detail={t}
            famous={famous.data ? famousEntry(famous.data.planets, id, t.candidate.name) : undefined}
          />
        )}
      </Async>
    </div>
  );
}

/** The dossier itself, with the link back to /planets when the target is on the famous list.
    Exported for its unit test. */
export function TargetCard({ detail, famous }: { detail: TargetDetail; famous?: FamousPlanet }) {
  const { candidate, star } = detail;
  useDocumentTitle(candidate.name ? `${candidate.name} · ExoDossier` : undefined);
  const nConflict = detail.conflict_attributes.length;
  const crosswalk = useMemo(() => groupBySource(detail.identifiers), [detail.identifiers]);
  const discovered = discoveredLine(detail.discovery);

  return (
    <div className="stack">
      {/* the chapter head every route opens with (Fraunces narrates); the candidate's name is
          the dossier's own heading below it, not the page title */}
      <header className="vhead">
        <div>
          <h1 className="vhead__title">Target</h1>
          <p className="vhead__desc">Every source&rsquo;s claim about one candidate, before resolution.</p>
        </div>
        <div className="inline">
          <Link to="/search" className="hint back-link">
            ‹ Search
          </Link>
          <span className="hint" aria-hidden="true">
            ·
          </span>
          <span className="hint">candidate #{candidate.candidate_id}</span>
          {famous ? (
            <>
              <span className="hint" aria-hidden="true">
                ·
              </span>
              <Link to="/planets" className="hint back-link">
                Famous planets
              </Link>
            </>
          ) : null}
        </div>
      </header>

      <div className={`idhead${nConflict > 0 ? " is-conflict" : ""}`}>
        <div>
          <h2 className="idhead__name">{candidate.name}</h2>
          <div className="idhead__host">
            host <span className="mono-hi">{star.name}</span>
            {star.tic_id ? <span className="muted"> · TIC {star.tic_id}</span> : null}
          </div>
          {discovered ? <div className="idhead__host">{discovered}</div> : null}
          <div className="idhead__badges">
            <DispositionBadge disposition={candidate.disposition} />
            {nConflict > 0 ? (
              <span className="badge badge--conflict">
                <span className="badge__glyph" aria-hidden="true" />
                {nConflict} conflicting {nConflict === 1 ? "attribute" : "attributes"}
              </span>
            ) : (
              <span className="badge">sources agree</span>
            )}
          </div>
        </div>
        <KeyValues detail={detail} />
      </div>

      {star.ra_deg != null && star.dec_deg != null ? (
        <Link
          to={followupHref(
            { ra_deg: star.ra_deg, dec_deg: star.dec_deg, name: star.name },
            detail.conflict_attributes,
          )}
          className="followup-link"
        >
          Check follow-up passes — which satellites cross this sightline when you observe it ›
        </Link>
      ) : null}

      <Panel
        title="Who says what"
        meta={
          nConflict > 0
            ? `${nConflict} attribute${nConflict === 1 ? " disagrees" : "s disagree"} across sources`
            : "every source's claim, by attribute"
        }
        flush
      >
        <WhoSaysWhat attributes={detail.attributes} />
        <p className="conflict-headline" style={{ borderTop: "1px solid var(--rule)", borderBottom: "none" }}>
          Highlighted rows are attributes where the catalogs disagree. Values are the per-source
          claims; &ldquo;Resolved&rdquo; is the graph&rsquo;s current canonical winner — surfaced,
          not adjudicated.
        </p>
      </Panel>

      {detail.roman ? (
        // by name: the candidate's number changes with every nightly rebuild, and a page left open
        // over one would list the files of another star
        <RomanPanel ident={candidate.name} star={star.name} coverage={detail.roman} />
      ) : null}

      <Panel
        title="Identifier crosswalk"
        meta={`${detail.identifiers.length === 1 ? "1 id" : `${detail.identifiers.length} ids`} · by source`}
        flush
      >
        {crosswalk.map(([source, ids]) => (
          <div className="crosswalk-src" key={source}>
            <div className="crosswalk-src__head">
              <SourceBadge source={source} />
              <span className="hint">{ids.length === 1 ? "1 id" : `${ids.length} ids`}</span>
            </div>
            {ids.map((id, i) => (
              <div className="idpair" key={`${id.id_type}-${id.id_value}-${i}`}>
                <span className="idpair__type">{id.id_type}</span>
                <span className="idpair__val">{id.id_value}</span>
                <span className="idpair__owner">{id.owner}</span>
              </div>
            ))}
          </div>
        ))}
      </Panel>

      {detail.sibling_candidates.length > 0 ? (
        <Panel
          title="Others in this system"
          meta={siblingSummary(detail.sibling_candidates)}
          flush
        >
          {detail.sibling_candidates.map((s) => (
            <Link key={s.candidate_id} to={`/target/${s.candidate_id}`} className="assert-line">
              <span className="assert-val mono-hi">{s.name}</span>
              <DispositionBadge disposition={s.disposition} />
            </Link>
          ))}
        </Panel>
      ) : null}
    </div>
  );
}

/** The figures a visitor looks for first: the planet's, then the star's, then where it is. The
    ones a source rarely gives (mass, orbit size, host mass, distance) appear only when there is
    a value, so a candidate with a bare transit does not open with a row of dashes. */
function KeyValues({ detail: { candidate, star } }: { detail: TargetDetail }) {
  const planet = (attribute: string, value: number | null | undefined) => (
    <Qualified attribute={attribute} value={value} qualifier={candidate.qualifiers?.[attribute]} />
  );
  const host = (attribute: string, value: number | null | undefined) => (
    <Qualified attribute={attribute} value={value} qualifier={star.qualifiers?.[attribute]} />
  );
  return (
    <div className="kv">
      <KV k="Period (d)">{planet("period_days", candidate.period_days)}</KV>
      <KV k="Radius (R⊕)">{planet("planet_radius_re", candidate.planet_radius_re)}</KV>
      {candidate.planet_mass_me != null ? (
        <KV k="Mass (M⊕)">{planet("planet_mass_me", candidate.planet_mass_me)}</KV>
      ) : null}
      {candidate.semi_major_axis_au != null ? (
        <KV k="Orbit size (au)">{planet("semi_major_axis_au", candidate.semi_major_axis_au)}</KV>
      ) : null}
      <KV k="Host Teff (K)">{host("teff_k", star.teff_k)}</KV>
      <KV k="Host R (R☉)">{host("rstar_rsun", star.rstar_rsun)}</KV>
      {star.mstar_msun != null ? (
        <KV k="Host mass (M☉)">{host("mstar_msun", star.mstar_msun)}</KV>
      ) : null}
      {star.distance_pc != null ? (
        <KV k="Distance (pc)">
          {host("distance_pc", star.distance_pc)}{" "}
          <span className="qual">{lightYears(star.distance_pc)}</span>
        </KV>
      ) : null}
      <KV k="RA (deg)">{star.ra_deg == null ? DASH : star.ra_deg.toFixed(4)}</KV>
      <KV k="Dec (deg)">{star.dec_deg == null ? DASH : star.dec_deg.toFixed(4)}</KV>
    </div>
  );
}

function KV({ k, children }: { k: string; children: ReactNode }) {
  return (
    <div className="kv__item">
      <span className="kv__k">{k}</span>
      <span className="kv__v">{children}</span>
    </div>
  );
}
