import type { Assertion, AttributeGroup, Qualifier, SetAside } from "../api/types";
import { attributeLabel, unitLabel } from "../lib/attributes";
import {
  cited,
  claimNumber,
  inOrder,
  leading,
  listLine,
  references,
  setAsideReason,
} from "../lib/claims";
import { dispositionMeta, sourceName } from "../lib/dispositions";
import { fmtExact, fmtNum, fmtValue } from "../lib/format";
import { fmtMargin, hasMargin, marginShown, resolvedMargin, tensionNote } from "../lib/margins";
import { periodNotes } from "../lib/periods";
import { fmtQualified, kindWord, qualifierTag, qualifierTitle } from "../lib/qualifiers";
import { ClaimStrip } from "./ClaimStrip";
import { Qualified } from "./Qualified";
import { SourceBadge } from "./SourceBadge";

/* The who-says-what table: one row per attribute, every source's claim side by side, with the
   cells that disagree across sources highlighted (the visual payoff). Per-source claims are
   collapsed to a summary (a value, or a range and how many references stand behind it), so a Teff
   row backed by 30+ papers still reads at a glance; the line under it names whose the two ends are
   and opens the whole list, each value with its own paper. Measurements, minimum masses, estimates
   and limits are summarized apart: a range running from a limit to a measurement would be a range
   of nothing. A claim that does not count (lib/claims.ts) stays in the list and out of the range. */

/** One source's claims of one kind: a value, or the lowest and the highest of several. */
export interface ClaimPart {
  qualifier: Qualifier | null;
  min: number;
  max: number;
  count: number;
  /** How far off the value can be; null for a range, and where its claims do not agree on it. */
  margin: string | null;
}

export interface SourceClaim {
  source: string;
  parts: ClaimPart[];
  /** How many claims the summary speaks for: all but the ones set aside. */
  count: number;
  dispositions: string[];
  /** The sources' own words when none of them map to a canonical disposition. */
  rawDispositions: string[];
  /** The citation, when one reference stands behind the whole summary. */
  ref: string | null;
  url: string | null;
  /** What opens the list of every claim; null when the summary already shows them all. */
  more: string | null;
  /** Why none of them counts, when none does. */
  aside: SetAside | null;
  /** Every claim of the source, in the list's order. */
  claims: Assertion[];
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
  return Array.from(bySource.entries()).map(([source, all]) => {
    const claims = inOrder(all);
    const items = leading(claims);
    const parts = KINDS.flatMap((qualifier) => {
      const said = items.filter((i) => (i.qualifier ?? null) === qualifier && claimNumber(i) !== null);
      const nums = said.map((i) => claimNumber(i)!);
      if (nums.length === 0) return [];
      const [min, max] = [Math.min(...nums), Math.max(...nums)];
      const margin = min === max ? marginShown(min, said) : null;
      return [{ qualifier, min, max, count: nums.length, margin }];
    });
    const dispositions = Array.from(
      new Set(items.map((i) => i.canonical_disposition).filter((d): d is string => Boolean(d))),
    );
    // a source value outside the seeded mapping reaches the browser with no canonical label;
    // the source still said something, so its own words show rather than a dash
    const rawDispositions = Array.from(
      new Set(items.map((i) => (i.value == null ? "" : String(i.value))).filter(Boolean)),
    );
    const refs = references(items);
    const only = refs.length === 1 ? refs[0] : null;
    return {
      source,
      parts,
      count: items.length,
      dispositions,
      rawDispositions,
      ref: only ? cited(only) : null,
      url: only?.source_url ?? null,
      more: listLine(claims),
      aside: items[0].set_aside ?? null,
      claims,
    };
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

/** "×2" beside a value, when the line below does not already say how many stand behind it. */
function Count({ claim, n }: { claim: SourceClaim; n: number }) {
  return n > 1 && !claim.more ? <span className="claim__canon">×{n}</span> : null;
}

function PartValue({
  claim,
  part,
  attribute,
}: {
  claim: SourceClaim;
  part: ClaimPart;
  attribute: string;
}) {
  // Compare the rendered figures, not the raw values: two publications 0.05% apart still read as
  // one value at display precision, and "8.74 – 8.74" is a non-range.
  const lo = fmtNum(part.min);
  const hi = fmtNum(part.max);
  const tag = qualifierTag(part.qualifier);
  // neither an estimate, a limit nor a claim set aside takes part in a disagreement, so none of
  // them wears its colour
  const apart = part.qualifier !== null || claim.aside !== null;
  return (
    <span className="claim__part" title={qualifierTitle(attribute, part.qualifier)}>
      <span className={`claim__val${apart ? " is-apart" : ""}`}>
        {fmtQualified(part.min, part.qualifier)}
        {lo === hi ? null : ` – ${fmtQualified(part.max, part.qualifier)}`}
      </span>
      {part.margin ? <span className="margin"> {part.margin}</span> : null}
      {tag ? <span className="qual">{tag}</span> : null}
      <Count claim={claim} n={part.count} />
    </span>
  );
}

function ClaimValue({ claim, group }: { claim: SourceClaim; group: AttributeGroup }) {
  if (group.kind === "disposition") {
    return (
      <>
        <DispositionValue claim={claim} />
        <Count claim={claim} n={claim.count} />
      </>
    );
  }
  if (claim.parts.length === 0) return <span className="dash">—</span>;
  return (
    <span className="claim__parts">
      {claim.parts.map((p) => (
        <PartValue key={p.qualifier ?? "value"} claim={claim} part={p} attribute={group.attribute} />
      ))}
    </span>
  );
}

/** A citation, leading to the paper on its own site when the source gives a link. */
function Citation({ text, url }: { text: string; url?: string | null }) {
  if (!url) return <>{text}</>;
  return (
    <a href={url} target="_blank" rel="noreferrer noopener">
      {text}
    </a>
  );
}

function SetAsideWords({ reason }: { reason: SetAside }) {
  const { words, why } = setAsideReason(reason);
  return (
    <span className="qual" title={why}>
      {words}
    </span>
  );
}

/** Every claim of one source: what it says, what kind of number that is when nobody measured it,
    and the paper it comes from. */
function ClaimList({ claims, kind }: { claims: Assertion[]; kind: AttributeGroup["kind"] }) {
  return (
    <ul className="claim-list">
      {claims.map((c, i) => {
        const ref = cited(c);
        return (
          <li key={i} className={c.set_aside ? "is-aside" : undefined}>
            <span className="claim-list__val">
              {kind === "disposition" ? c.value : fmtExact(c.value)}
              {hasMargin(c) ? <span className="margin"> {fmtMargin(c)}</span> : null}
            </span>
            <span className="claim-list__who">
              {c.qualifier ? <span className="qual">{kindWord(c.qualifier)}</span> : null}
              {ref ? <Citation text={ref} url={c.source_url} /> : null}
              {c.set_aside ? <SetAsideWords reason={c.set_aside} /> : null}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

function Claim({ claim, group }: { claim: SourceClaim; group: AttributeGroup }) {
  return (
    <div className="claim">
      <div className="claim__head">
        <SourceBadge source={claim.source} />
        <ClaimValue claim={claim} group={group} />
        {claim.aside ? <SetAsideWords reason={claim.aside} /> : null}
      </div>
      {claim.ref ? (
        <div className="claim__ref">
          <Citation text={claim.ref} url={claim.url} />
        </div>
      ) : null}
      {claim.more ? (
        <details className="claim__more">
          <summary>{claim.more}</summary>
          <ClaimList claims={claim.claims} kind={group.kind} />
        </details>
      ) : null}
    </div>
  );
}

function AttributeRow({ group, method }: { group: AttributeGroup; method?: string | null }) {
  const claims = summarize(group.assertions);
  const unit = unitLabel(group.unit);
  const notes = [
    ...(group.attribute === "period_days" ? periodNotes(group.assertions, group.resolved) : []),
    tensionNote(group.tension),
  ].filter((note) => note !== null);
  const margin = resolvedMargin(group);
  return (
    // the roles say what the elements already are: on a phone the row is laid out as a grid, and
    // some browsers then stop telling a screen reader that it is one (theme.css)
    <tr role="row" className={group.conflict ? "is-conflict" : undefined}>
      <th role="rowheader" className="claims__attr" scope="row" title={group.attribute}>
        {attributeLabel(group.attribute, method)}
        {group.conflict ? (
          <span className="claims__flag" role="img" aria-label="sources disagree" title="sources disagree" />
        ) : null}
        {/* the space is for a screen reader on a phone, where both stand on one line: "PERIODd" */}
        {unit ? <> <div className="claims__unit">{unit}</div></> : null}
      </th>
      <td role="cell" className="claims__resolved-cell">
        <span className="claims__resolved">
          {typeof group.resolved === "number" ? (
            <Qualified
              attribute={group.attribute}
              value={group.resolved}
              qualifier={group.resolved_qualifier}
            />
          ) : group.kind === "disposition" && group.resolved ? (
            // in the words of the claims beside it: "False positive", not FALSE_POSITIVE
            dispositionMeta(group.resolved).label
          ) : (
            fmtValue(group.resolved)
          )}
          {margin ? <span className="margin"> {margin}</span> : null}
        </span>
      </td>
      <td role="cell" className={`claims__said${group.conflict ? " is-conflict" : ""}`}>
        <div className="claims__split">
          <ClaimStrip group={group} method={method} />
          <div>
            {claims.map((c) => (
              <Claim key={c.source} claim={c} group={group} />
            ))}
            {notes.map((note) => (
              <p className="claims__note" key={note}>
                {note}.
              </p>
            ))}
          </div>
        </div>
      </td>
    </tr>
  );
}

/** What the codes in the table stand for, for the sources it quotes. In words on the page: a phone
    shows no tooltip, and paper none either. */
export function SourceKey({ attributes }: { attributes: AttributeGroup[] }) {
  const sources = new Set(attributes.flatMap((g) => g.assertions.map((a) => a.source)));
  return (
    <ul className="source-key">
      {[...sources].sort().map((s) => (
        <li key={s}>
          <SourceBadge source={s} /> {sourceName(s)}
        </li>
      ))}
    </ul>
  );
}

/** `method` is how the planet was discovered, which decides what one of the numbers is. */
export function WhoSaysWhat({ attributes, method }: { attributes: AttributeGroup[]; method?: string | null }) {
  return (
    <div className="table-wrap">
      <table className="claims" role="table">
        <thead role="rowgroup">
          <tr role="row">
            <th role="columnheader">Attribute</th>
            <th role="columnheader">Resolved</th>
            <th role="columnheader">Who says what, by source</th>
          </tr>
        </thead>
        <tbody role="rowgroup">
          {attributes.map((g) => (
            <AttributeRow key={g.attribute} group={g} method={method} />
          ))}
        </tbody>
      </table>
    </div>
  );
}
