import type { Assertion, AttributeGroup, Qualifier } from "../api/types";
import { fmtNum, fmtValue } from "../lib/format";
import { fmtQualified, qualifierTag, qualifierTitle } from "../lib/qualifiers";
import { dispositionMeta } from "../lib/dispositions";
import { attributeLabel, unitLabel } from "../lib/attributes";
import { Qualified } from "./Qualified";
import { SourceBadge } from "./SourceBadge";

/* The who-says-what table: one row per attribute, every source's claim side by side, with the
   cells that disagree across sources highlighted (the visual payoff). Per-source claims are
   collapsed to a summary — a value or a min–max range with a publication count — so a Teff row
   backed by 30+ ps publications still reads at a glance while keeping full provenance one row away
   (the ps citation is shown when a source carries one). Measurements, minimum masses, estimates
   and limits are summarized apart: a range running from a limit to a measurement would be a
   range of nothing. */

/** One source's claims of one kind: a value, or the lowest and the highest of several. */
export interface ClaimPart {
  qualifier: Qualifier | null;
  min: number;
  max: number;
  count: number;
}

export interface SourceClaim {
  source: string;
  parts: ClaimPart[];
  count: number;
  dispositions: string[];
  /** The sources' own words when none of them map to a canonical disposition. */
  rawDispositions: string[];
  ref: string | null;
}

/** The order a cell lists its kinds in: what was measured first, limits last. */
const KINDS: (Qualifier | null)[] = [null, "msini", "calculated", "lower_limit", "upper_limit"];

/** Exported for its unit test. */
export function summarize(assertions: Assertion[]): SourceClaim[] {
  const bySource = new Map<string, Assertion[]>();
  for (const a of assertions) {
    const arr = bySource.get(a.source) ?? [];
    arr.push(a);
    bySource.set(a.source, arr);
  }
  return Array.from(bySource.entries()).map(([source, items]) => {
    const parts = KINDS.flatMap((qualifier) => {
      const nums = items
        .filter((i) => (i.qualifier ?? null) === qualifier)
        .map((i) => Number(i.value))
        .filter((n) => Number.isFinite(n));
      if (nums.length === 0) return [];
      return [{ qualifier, min: Math.min(...nums), max: Math.max(...nums), count: nums.length }];
    });
    const dispositions = Array.from(
      new Set(items.map((i) => i.canonical_disposition).filter((d): d is string => Boolean(d))),
    );
    // a source value outside the seeded mapping reaches the browser with no canonical label;
    // the source still said something, so its own words show rather than a dash
    const rawDispositions = Array.from(
      new Set(items.map((i) => (i.value == null ? "" : String(i.value))).filter(Boolean)),
    );
    // "Calculated Value" is the Archive's word for an estimate, which the value already carries
    const ref = items.find((i) => i.source_ref && i.qualifier !== "calculated")?.source_ref ?? null;
    return { source, parts, count: items.length, dispositions, rawDispositions, ref };
  });
}

function DispositionValue({ claim }: { claim: SourceClaim }) {
  if (claim.dispositions.length > 0) {
    return (
      <span className="claim__val">
        {claim.dispositions.map((d) => dispositionMeta(d).label).join(" / ")}
      </span>
    );
  }
  if (claim.rawDispositions.length > 0) {
    return (
      <span className="claim__val" title="not in the canonical disposition mapping">
        {claim.rawDispositions.join(" / ")}
      </span>
    );
  }
  return <span className="dash">—</span>;
}

function PartValue({ part, attribute }: { part: ClaimPart; attribute: string }) {
  // Compare the rendered figures, not the raw values: two publications 0.05% apart still read as
  // one value at display precision, and "8.74 – 8.74" is a non-range.
  const lo = fmtNum(part.min);
  const hi = fmtNum(part.max);
  const tag = qualifierTag(part.qualifier);
  return (
    <span className="claim__part" title={qualifierTitle(attribute, part.qualifier)}>
      {/* an estimate or a limit takes no part in a disagreement, so it never wears its colour */}
      <span className={`claim__val${part.qualifier ? " is-apart" : ""}`}>
        {fmtQualified(part.min, part.qualifier)}
        {lo === hi ? null : ` – ${fmtQualified(part.max, part.qualifier)}`}
      </span>
      {tag ? <span className="qual">{tag}</span> : null}
      {part.count > 1 ? <span className="claim__canon">×{part.count}</span> : null}
    </span>
  );
}

function ClaimValue({ claim, group }: { claim: SourceClaim; group: AttributeGroup }) {
  if (group.kind === "disposition") {
    return (
      <>
        <DispositionValue claim={claim} />
        {claim.count > 1 ? <span className="claim__canon">×{claim.count}</span> : null}
      </>
    );
  }
  if (claim.parts.length === 0) return <span className="dash">—</span>;
  return (
    <span className="claim__parts">
      {claim.parts.map((p) => (
        <PartValue key={p.qualifier ?? "value"} part={p} attribute={group.attribute} />
      ))}
    </span>
  );
}

function AttributeRow({ group }: { group: AttributeGroup }) {
  const claims = summarize(group.assertions);
  const unit = unitLabel(group.unit);
  return (
    <tr className={group.conflict ? "is-conflict" : undefined}>
      <th className="claims__attr" scope="row" title={group.attribute}>
        {attributeLabel(group.attribute)}
        {group.conflict ? (
          <span className="claims__flag" role="img" aria-label="sources disagree" title="sources disagree" />
        ) : null}
        {unit ? <div className="claims__unit">{unit}</div> : null}
      </th>
      <td>
        <span className="claims__resolved">
          {typeof group.resolved === "number" ? (
            <Qualified
              attribute={group.attribute}
              value={group.resolved}
              qualifier={group.resolved_qualifier}
            />
          ) : (
            fmtValue(group.resolved)
          )}
        </span>
      </td>
      <td className={group.conflict ? "is-conflict" : undefined}>
        {claims.map((c) => (
          <div className="claim" key={c.source}>
            <div className="claim__head">
              <SourceBadge source={c.source} />
              <ClaimValue claim={c} group={group} />
            </div>
            {c.ref ? <div className="claim__ref">{c.ref}</div> : null}
          </div>
        ))}
      </td>
    </tr>
  );
}

export function WhoSaysWhat({ attributes }: { attributes: AttributeGroup[] }) {
  return (
    <div className="table-wrap">
      <table className="claims">
        <thead>
          <tr>
            <th>Attribute</th>
            <th>Resolved</th>
            <th>Who says what — by source</th>
          </tr>
        </thead>
        <tbody>
          {attributes.map((g) => (
            <AttributeRow key={g.attribute} group={g} />
          ))}
        </tbody>
      </table>
    </div>
  );
}
