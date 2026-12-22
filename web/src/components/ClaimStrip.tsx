import type { Assertion, AttributeGroup } from "../api/types";
import { useWidth } from "../hooks/useWidth";
import { attributeLabel, unitLabel } from "../lib/attributes";
import { claimLine, claimNumber, inOrder, isLimit, rangeInWords } from "../lib/claims";
import { sourceClass } from "../lib/dispositions";
import { fmtNum } from "../lib/format";
import { hasMargin, spanOf, withRoom } from "../lib/margins";

/* One attribute's claims on one axis: a lane for each source, a dot for each claim, a line at the
   resolved value. "2,520 to 5,780" looks like chaos; drawn, it is five papers side by side and one
   default far away. Plain SVG at the measured width, like the story charts, with their tooltips. */

const R = 4;
/** Dots that would share a spot stand above and below each other, this far apart ... */
const ROW = 7;
/** ... in these rows, the middle one first. More than that overlap: a full column reads "many". */
const ROWS = [0, -1, 1, -2, 2];
const LANE = 16;
/** px a character takes: a lane's name (--fs-micro) and the numbers under the axis (--fs-xs). */
const NAME_CH = 7;
const NUMBER_CH = 7.2;

/** The epochs a planet's sources give are different transits of it, so their spread is no
    disagreement and means nothing on an axis. */
const NOT_DRAWN = new Set(["epoch_bjd"]);

interface Dot {
  claim: Assertion;
  value: number;
  x: number;
  row: number;
  /** the ends of the line that shows its margin, in the picture; null without one */
  line: [number, number] | null;
}
interface Lane {
  source: string;
  y: number;
  height: number;
  dots: Dot[];
}
interface Strip {
  lanes: Lane[];
  height: number;
  /** Where the plot begins, right of the lanes' names. */
  left: number;
  log: boolean;
  /** x of the resolved value, null when there is none. */
  resolved: number | null;
  low: number;
  high: number;
}

type Numbered = Pick<Dot, "claim" | "value">;

/** A linear axis is never shorter than this share of the largest value: stretched to its own
    spread, a 1% difference would look like a 100% one, and every row of the table like a dispute. */
const AXIS = 0.1;
/** On such an axis claims this close together are a dot's width apart and stand on one spot. */
const ONE_SPOT = 0.03 * AXIS;

/** The claims to draw, from the lowest up; none when there is nothing to see: fewer than three
    numbers, or all of them on one spot. */
function drawn(group: AttributeGroup): Numbered[] {
  if (group.kind !== "numeric" || NOT_DRAWN.has(group.attribute)) return [];
  const claims = inOrder(group.assertions).flatMap((claim) => {
    const value = claimNumber(claim);
    return value === null ? [] : [{ claim, value }];
  });
  if (claims.length < 3) return [];
  const [low, high] = [claims[0].value, claims[claims.length - 1].value];
  return high - low < ONE_SPOT * Math.max(Math.abs(low), Math.abs(high)) ? [] : claims;
}

/** Every dot in its place. */
function layout(group: AttributeGroup, claims: Numbered[], width: number): Strip {
  const low = claims[0].value;
  const high = claims[claims.length - 1].value;
  const at = typeof group.resolved === "number" ? group.resolved : null;
  const min = Math.min(low, at ?? low);
  const max = Math.max(high, at ?? high);
  const log = min > 0 && max / min > 10;
  const scale = (v: number) => (log ? Math.log10(v) : v);
  const slack = log ? 0 : Math.max(0, AXIS * Math.max(Math.abs(min), Math.abs(max)) - (max - min)) / 2;
  // a limit's own margin would be drawn around a value that nobody claims
  const spans = new Map(
    claims
      .filter(({ claim }) => hasMargin(claim) && !isLimit(claim.qualifier))
      .map(({ claim, value }): [Assertion, [number, number]] => {
        const [lowest, highest] = spanOf(claim, value);
        return [claim, [log && lowest <= 0 ? -Infinity : scale(lowest), scale(highest)]];
      }),
  );
  const [from, to] = withRoom([scale(min) - slack, scale(max) + slack], [...spans.values()]);

  // the sources in the order the cell lists them
  const sources = [...new Set(group.assertions.map((a) => a.source))].filter((s) =>
    claims.some((c) => c.claim.source === s),
  );
  const left = Math.max(...sources.map((s) => s.length)) * NAME_CH + 14;
  const right = width - R - 3;
  const px = (scaled: number) => left + ((scaled - from) / (to - from)) * (right - left);
  const x = (v: number) => px(scale(v));

  let y = 0;
  const lanes = sources.map((source): Lane => {
    const last = new Map<number, number>();
    const ends = new Map<number, number>();
    const dots = claims
      .filter((c) => c.claim.source === source)
      .map((c): Dot => {
        const cx = x(c.value);
        const reach = spans.get(c.claim);
        const line: Dot["line"] = reach
          ? [Math.max(px(reach[0]), left), Math.min(px(reach[1]), right)]
          : null;
        const [begin, end] = line ?? [cx - R, cx + R];
        // a row where neither the dots nor the lines touch, or else only the lines do
        const row =
          ROWS.find((r) => begin >= (ends.get(r) ?? -Infinity)) ??
          ROWS.find((r) => cx - (last.get(r) ?? -Infinity) >= 2 * R) ??
          ROWS.reduce((a, b) => (last.get(b)! < last.get(a)! ? b : a));
        last.set(row, cx);
        ends.set(row, Math.max(end, cx + R, ends.get(row) ?? -Infinity));
        return { ...c, x: cx, row, line };
      });
    const height = LANE + 2 * ROW * Math.max(...dots.map((d) => Math.abs(d.row)));
    const lane = { source, y, height, dots };
    y += height;
    return lane;
  });
  return { lanes, height: y, left, log, resolved: at === null ? null : x(at), low, high };
}

/** The two numbers under the axis, each below its dot, moved apart and into the picture where they
    would touch or run out of it: [x of the middle of the low one, of the high one]. */
function placeEnds(xs: [number, number], texts: [string, string], width: number): [number, number] {
  const [a, b] = texts.map((t) => (t.length * NUMBER_CH) / 2);
  const gap = a + b + 10;
  let [lo, hi] = xs;
  if (hi - lo < gap) {
    const mid = (lo + hi) / 2 + (a - b) / 2;
    [lo, hi] = [mid - gap / 2, mid + gap / 2];
  }
  lo = Math.max(lo, a);
  hi = Math.min(Math.max(hi, lo + gap), width - b);
  return [Math.min(lo, hi - gap), hi];
}

/** The picture in a sentence. */
function sentence(group: AttributeGroup, strip: Strip, method?: string | null): string {
  const dots = strip.lanes.flatMap((l) => l.dots);
  const aside = dots.filter((d) => d.claim.set_aside).length;
  const sources = strip.lanes.length;
  let text =
    `${attributeLabel(group.attribute, method)}: ${dots.length} claims by ` +
    `${sources === 1 ? "one source" : `${sources} sources`}, ` +
    rangeInWords(dots.map((d) => d.claim), group.unit);
  if (aside > 0) text += `, ${aside} of the ${dots.length} set aside`;
  if (typeof group.resolved === "number") {
    const { resolved } = group;
    const near = dots.filter((d) => Math.abs(d.value - resolved) <= 0.05 * Math.abs(resolved)).length;
    text += `. ${near} lie within 5% of the resolved value, ${fmtNum(resolved)}`;
  }
  return `${text}.`;
}

const LINES = 8;

/** What a tooltip says of the dots under the pointer, a line each. */
function tooltip(dots: Dot[], unit: string | null): string {
  const lines = dots.slice(0, LINES).map(({ claim }) => claimLine(claim, unit));
  if (dots.length > LINES) lines.push(`and ${dots.length - LINES} more`);
  return lines.join("\n");
}

/** Dots close enough for one tooltip. */
function clusters(dots: Dot[]): Dot[][] {
  const out: Dot[][] = [];
  for (const d of dots) {
    const last = out[out.length - 1];
    if (last && d.x - last[0].x <= 3 * R) last.push(d);
    else out.push([d]);
  }
  return out;
}

/** Whether an attribute gets a drawing. */
export const isDrawn = (group: AttributeGroup) => drawn(group).length > 0;

/** What the marks mean, once for all the drawings of a page; the lanes name their sources. */
export function StripKey({ attributes }: { attributes: AttributeGroup[] }) {
  const shown = attributes.filter(isDrawn);
  if (shown.length === 0) return null;
  const lines = shown.some((g) => g.assertions.some((a) => hasMargin(a) && !isLimit(a.qualifier)));
  return (
    <>
      <span className="strip-key">
        <svg className="strip__lane" width={lines ? 24 : 10} height={10} aria-hidden="true">
          {lines ? <line className="chart-margin" x1={0} x2={24} y1={5} y2={5} /> : null}
          <circle className="strip__dot" cx={lines ? 12 : 5} cy={5} r={R} />
        </svg>
        {lines ? "claim and its margin" : "claim"}
      </span>
      <span className="strip-key">
        <svg className="strip__lane" width={10} height={10} aria-hidden="true">
          <circle className="strip__dot is-hollow" cx={5} cy={5} r={R} />
        </svg>
        estimate, limit or set aside
      </span>
      <span className="strip-key">
        <svg width={10} height={14} aria-hidden="true">
          <line className="strip__resolved" x1={5} x2={5} y1={0} y2={14} />
        </svg>
        resolved value
      </span>
    </>
  );
}

export function ClaimStrip({ group, method }: { group: AttributeGroup; method?: string | null }) {
  const claims = drawn(group);
  return claims.length > 0 ? <Drawing group={group} claims={claims} method={method} /> : null;
}

function Drawing({ group, claims, method }: { group: AttributeGroup; claims: Numbered[]; method?: string | null }) {
  const [ref, width] = useWidth<HTMLDivElement>(320);
  const W = Math.max(width, 200);
  const strip = layout(group, claims, W);
  const { lanes, height, left, log, resolved } = strip;
  const unit = unitLabel(group.unit);
  const dots = lanes.flatMap((l) => l.dots);
  const texts: [string, string] = [fmtNum(strip.low), fmtNum(strip.high)];
  const ends = placeEnds(
    [Math.min(...dots.map((d) => d.x)), Math.max(...dots.map((d) => d.x))],
    texts,
    W,
  );
  return (
    <div className="story-plot strip" ref={ref}>
      {/* the viewBox is for paper only, where the picture shrinks to a width nobody measured */}
      <svg
        className="story-svg"
        width={W}
        height={height + 16}
        viewBox={`0 0 ${W} ${height + 16}`}
        role="img"
        aria-label={sentence(group, strip, method)}
      >
        {lanes.map((l) => (
          <line key={l.source} className="story-grid" x1={left} x2={W} y1={l.y + l.height / 2} y2={l.y + l.height / 2} />
        ))}
        {resolved === null ? null : (
          <line className="strip__resolved" x1={resolved} x2={resolved} y1={0} y2={height} />
        )}
        {lanes.map((l) => {
          const mid = l.y + l.height / 2;
          return (
            <g key={l.source} className={`strip__lane ${sourceClass(l.source)}`}>
              <text className="story-axis" x={left - 10} y={mid + 3.5} textAnchor="end">
                {l.source}
              </text>
              {l.dots.map((d, i) =>
                d.line ? (
                  <line
                    key={i}
                    className={`chart-margin${d.claim.set_aside ? " is-aside" : ""}`}
                    x1={d.line[0]}
                    x2={d.line[1]}
                    y1={mid + d.row * ROW}
                    y2={mid + d.row * ROW}
                  />
                ) : null,
              )}
              {l.dots.map((d, i) => (
                <circle
                  key={i}
                  className={`strip__dot${d.claim.qualifier || d.claim.set_aside ? " is-hollow" : ""}${
                    d.claim.set_aside ? " is-aside" : ""
                  }`}
                  cx={d.x}
                  cy={mid + d.row * ROW}
                  r={R}
                />
              ))}
              {/* hover targets wider than the marks, each with its own tooltip */}
              {clusters(l.dots).map((c) => (
                <rect
                  key={c[0].x}
                  className="story-hit"
                  x={c[0].x - 9}
                  y={l.y}
                  width={c[c.length - 1].x - c[0].x + 18}
                  height={l.height}
                >
                  <title>{tooltip(c, unit)}</title>
                </rect>
              ))}
            </g>
          );
        })}
        {texts.map((t, i) => (
          <text key={i} className="story-value" x={ends[i]} y={height + 12} textAnchor="middle">
            {t}
          </text>
        ))}
        {log ? (
          <text className="story-axis" x={(ends[0] + ends[1]) / 2} y={height + 12} textAnchor="middle">
            log scale
          </text>
        ) : null}
      </svg>
    </div>
  );
}
