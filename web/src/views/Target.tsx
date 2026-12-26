import { Fragment, useMemo, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import { getFamousPlanets } from "../api/client";
import type { FamousPlanet, Identifier, LatestPapers, Sibling, TargetDetail } from "../api/types";
import { useApi } from "../hooks/useApi";
import { useTarget } from "../hooks/useTarget";
import { DASH } from "../lib/format";
import { archiveLinks } from "../lib/archives";
import { attributeLabel } from "../lib/attributes";
import { onlySource, severalSolutions } from "../lib/claims";
import { claimsCsv, csvName, downloadCsv } from "../lib/claimsCsv";
import { resolvedMargin, SURE } from "../lib/margins";
import { dispositionMeta, sourceName } from "../lib/dispositions";
import { famousEntry } from "../lib/famous";
import { planetPath } from "../lib/planetLink";
import { discoveredLine, lightYears } from "../lib/roman";
import { fmtDayBefore } from "../lib/stories";
import { StripKey } from "../components/ClaimStrip";
import { ChangedNumbers, CitedDebut, FirstNumbers } from "../components/PaperNumbers";
import { PaperYears } from "../components/PaperYears";
import { Panel } from "../components/Panel";
import { DispositionBadge } from "../components/DispositionBadge";
import { NameAhead } from "../components/NameAhead";
import { Qualified } from "../components/Qualified";
import { RomanPanel } from "../components/RomanPanel";
import { SourceBadge } from "../components/SourceBadge";
import { SourceKey, WhoSaysWhat } from "../components/WhoSaysWhat";
import { Async } from "../components/States";
import { useDocumentTitle } from "../seo";
import { NotFound } from "./NotFound";

/** The verdicts of a planet. */
const PLANETS = ["CONFIRMED", "KNOWN_PLANET", "CONTROVERSIAL"];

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
    const label = s.disposition ? dispositionMeta(s.disposition).label.toLowerCase() : "without a verdict";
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
  const detail = useTarget(id);
  // only for the link back to /planets: a failed or slow list leaves the dossier as it was
  const famous = useApi(() => getFamousPlanets(), []);

  // a dead link or a name that nobody has, not a lost signal: asking again does not help
  if (detail.error?.startsWith("404 ")) return <NotFound target={id} />;

  return (
    <div className="view fadein">
      <div className="stack">
        <TargetHead
          famous={
            detail.data && famous.data
              ? famousEntry(famous.data.planets, id, detail.data.candidate.name)
              : undefined
          }
        />
        {detail.data ? null : <NameAhead loading={detail.loading} />}
        <Async state={detail} loadingLabel="Resolving target" loadingRows={10}>
          {(t) => <TargetCard detail={t} />}
        </Async>
      </div>
    </div>
  );
}

/** The chapter head every route opens with (Fraunces narrates), with the link back to /planets when
    the target is on the famous list. Here it is no heading: the page is about the planet on the card
    below, whose name is the h1, the words a screen reader says when a link to the planet opens.
    Exported for its unit test. */
export function TargetHead({ famous }: { famous?: FamousPlanet }) {
  return (
    <header className="vhead">
      <div>
        <p className="vhead__title">Target</p>
        <p className="vhead__desc">What every source says about one target, side by side.</p>
      </div>
      <div className="inline">
        <Link to="/search" className="hint back-link">
          ‹ Search
        </Link>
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
  );
}

/** What a planet or its star is called besides its place in a catalog: Dimidium for 51 Peg b,
    Helvetios for 51 Peg. One planet has two, of which one began as a misspelling. */
function properNames(identifiers: Identifier[], owner: Identifier["owner"]): string {
  const names = identifiers.filter((i) => i.owner === owner && i.id_type === "proper_name");
  return [...new Set(names.map((i) => i.id_value))].sort().join(" or ");
}

/** The dossier itself. Exported for its unit test. */
export function TargetCard({ detail }: { detail: TargetDetail }) {
  const { candidate, star } = detail;
  useDocumentTitle(candidate.name ? `${candidate.name} · ExoDossier` : undefined);
  const nConflict = detail.conflict_attributes.length;
  const crosswalk = useMemo(() => groupBySource(detail.identifiers), [detail.identifiers]);
  const elsewhere = archiveLinks(detail);
  const called = properNames(detail.identifiers, "candidate");
  const hostCalled = properNames(detail.identifiers, "star");
  const discovered = discoveredLine(detail.discovery);
  const only = onlySource(detail.attributes);
  // what the verdict on the badge leaves out: that NASA has dropped the planet, or what an unusual
  // word means
  const verdict = dispositionMeta(candidate.disposition).title;
  // The graph calls every entry a candidate, and in the list of names that read as a verdict: the
  // word stood beside a confirmed planet's own name.
  const kind = PLANETS.includes(candidate.disposition ?? "") ? "planet" : "candidate";

  return (
    <div className="stack">
      <div className={`idhead${nConflict > 0 ? " is-conflict" : ""}`}>
        <div>
          <h1 className="idhead__name">{candidate.name}</h1>
          {called ? (
            <div className="idhead__host">
              also called <span className="mono-hi">{called}</span>
            </div>
          ) : null}
          <div className="idhead__host">
            host <span className="mono-hi">{star.name}</span>
            {hostCalled ? `, also called ${hostCalled}` : null}
            {/* most hosts of a candidate have no other name than their TIC number */}
            {star.tic_id && star.name !== `TIC ${star.tic_id}` ? (
              <span className="muted"> · TIC {star.tic_id}</span>
            ) : null}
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
              <span className="badge">
                {only ? `one source: ${sourceName(only)}` : "no disagreement recorded"}
              </span>
            )}
          </div>
          {detail.not_in_planet_tables ? (
            <p className="idhead__note">
              NASA&rsquo;s planet tables do not list this planet; only its Kepler table calls it
              confirmed.
            </p>
          ) : null}
          {verdict ? <p className="idhead__note">{verdict}.</p> : null}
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
          Check follow-up passes: which satellites cross this sightline&nbsp;›
        </Link>
      ) : null}

      {detail.new_papers ? <NewPapers papers={detail.new_papers} /> : null}

      <Panel
        title="Who says what"
        meta={
          nConflict > 0
            ? `${nConflict} attribute${nConflict === 1 ? " disagrees" : "s disagree"} across sources`
            : "every source's claim, by attribute"
        }
        flush
      >
        <div className="claims-bar">
          <StripKey attributes={detail.attributes} />
          <button
            type="button"
            className="btn"
            onClick={() => downloadCsv(csvName(candidate.name), claimsCsv(detail.attributes))}
          >
            Download CSV
          </button>
        </div>
        <WhoSaysWhat attributes={detail.attributes} method={detail.discovery?.method} />
        <SourceKey attributes={detail.attributes} />
        <p className="conflict-headline" style={{ borderBottom: "none" }}>
          Highlighted rows are attributes where the catalogs disagree. &ldquo;Resolved&rdquo; is the
          value this site shows first: its pick among the claims, not a verdict. A dash there means
          that it picks none.
          {detail.attributes.some((g) => g.assertions.some((a) => a.err_plus || a.err_minus)) ? (
            <>
              {" "}
              The margin after ± is how far off a value probably is, by its own source: the true one lies
              within it about two times in three.
            </>
          ) : null}
          {detail.attributes.some((g) => g.tension) ? (
            <>
              {" "}
              σ weighs the gap between two values against both their margins, and from {SURE}σ on the
              margins do not explain it.
            </>
          ) : null}
          {detail.attributes.some((g) => g.assertions.some((a) => a.set_aside)) ? (
            <>
              {" "}
              A claim that is &ldquo;set aside&rdquo; does not count as a disagreement; the list it
              stands in says why.
            </>
          ) : null}
          {detail.discovery?.method === "Microlensing" && severalSolutions(detail.attributes) ? (
            <>
              {" "}
              This planet was found by microlensing: several solutions can fit one light curve, and a
              paper lists them all, so a range from one paper is nobody&rsquo;s error.
            </>
          ) : null}
        </p>
      </Panel>

      <PaperYears attributes={detail.attributes} method={detail.discovery?.method} />

      {detail.roman ? (
        // not by the candidate's number: it changes with every nightly rebuild, and a page left open
        // over one would list the files of another star
        <RomanPanel
          ident={candidate.preferred_id ?? candidate.name}
          star={star.name}
          coverage={detail.roman}
        />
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
                <span className="idpair__type">{id.id_type.replace("_", " ")}</span>
                <span className="idpair__val">{id.id_value}</span>
                <span className="idpair__owner">{id.owner === "candidate" ? kind : id.owner}</span>
              </div>
            ))}
          </div>
        ))}
        {elsewhere.length > 0 ? (
          <div className="crosswalk-src">
            <div className="crosswalk-src__head">
              <span className="hint">On the archives&rsquo; own sites</span>
            </div>
            <ul className="archive-links">
              {elsewhere.map(({ site, what, href }) => (
                <li key={href}>
                  <a href={href} target="_blank" rel="noreferrer noopener">
                    {what} at {site === "ExoFOP" ? site : `the ${site}`}
                  </a>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </Panel>

      {(detail.same_signal ?? []).map((s) => (
        <p className="footnote" key={s.candidate_id}>
          Same signal, also listed as{" "}
          <Link to={planetPath(s, s.name)}>{s.name}</Link>
          {s.tic_id ? ` (TIC ${s.tic_id})` : ""}
          {s.disposition ? `: ${dispositionMeta(s.disposition).label.toLowerCase()}` : ""}
        </p>
      ))}

      {detail.sibling_candidates.length > 0 ? (
        <Panel
          title="Others in this system"
          meta={siblingSummary(detail.sibling_candidates)}
          flush
        >
          {detail.sibling_candidates.map((s) => (
            <Link key={s.candidate_id} to={planetPath(s, s.name)} className="assert-line">
              <span className="assert-val mono-hi">{s.name}</span>
              <DispositionBadge disposition={s.disposition} />
            </Link>
          ))}
        </Panel>
      ) : null}
    </div>
  );
}

/** What new papers changed about this planet. The list of the new papers leads here, and the claims
    below, in the order of their values, do not say which of them came last. */
function NewPapers({ papers }: { papers: LatestPapers }) {
  const { as_of: asOf, since, changed, first, new: added } = papers;
  return (
    <Panel title="New papers" meta={`released since ${fmtDayBefore(since, asOf)}`} flush>
      {changed.length > 0 ? <ChangedNumbers rows={changed} asOf={asOf} ownPage /> : null}
      {first.length > 0 ? <FirstNumbers rows={first} asOf={asOf} ownPage /> : null}
      <p className="conflict-headline" style={{ borderBottom: "none" }}>
        {added.map((planet) => (
          <Fragment key={planet.released}>
            A new planet: NASA&rsquo;s archive {planet.corrected ? "had it by" : "has had it since"}{" "}
            {fmtDayBefore(planet.released, asOf)}, from{" "}
            <CitedDebut planet={planet} />.{" "}
          </Fragment>
        ))}
        {changed.length > 0
          ? "“Before” is the number of the most recent earlier paper that gives one. What every source says is below. "
          : null}
        <Link to="/papers">What new papers changed on other planets</Link>
      </p>
    </Panel>
  );
}

/** The figures a visitor looks for first: the planet's, then the star's, then where it is. The
    ones a source rarely gives (mass, orbit size, host mass, distance) appear only when there is
    a value, so a candidate with a bare transit does not open with a row of dashes. */
function KeyValues({ detail: { candidate, star, discovery, attributes } }: { detail: TargetDetail }) {
  const figure = (of: typeof candidate | typeof star, attribute: string, value: number | null | undefined) => {
    const claims = attributes.find((group) => group.attribute === attribute);
    return (
      <Qualified
        attribute={attribute}
        value={value}
        qualifier={of.qualifiers?.[attribute]}
        margin={claims && resolvedMargin(claims)}
      />
    );
  };
  const planet = (attribute: string, value: number | null | undefined) => figure(candidate, attribute, value);
  const host = (attribute: string, value: number | null | undefined) => figure(star, attribute, value);
  return (
    <div className="kv">
      <KV k="Period (d)">{planet("period_days", candidate.period_days)}</KV>
      <KV k="Radius (R⊕)">{planet("planet_radius_re", candidate.planet_radius_re)}</KV>
      {candidate.planet_mass_me != null ? (
        <KV k="Mass (M⊕)">{planet("planet_mass_me", candidate.planet_mass_me)}</KV>
      ) : null}
      {candidate.semi_major_axis_au != null ? (
        <KV k={`${attributeLabel("semi_major_axis_au", discovery?.method)} (au)`}>
          {planet("semi_major_axis_au", candidate.semi_major_axis_au)}
        </KV>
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
