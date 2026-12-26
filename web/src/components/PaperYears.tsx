import type { Assertion, AttributeGroup, Qualifier } from "../api/types";
import { useWidth } from "../hooks/useWidth";
import { attributeLabel, unitLabel } from "../lib/attributes";
import { claimLine, isLimit, rangeInWords, references } from "../lib/claims";
import { fmtNum } from "../lib/format";
import { hasMargin, spanOf } from "../lib/margins";
import { histories, valueAxis, yearTicks, type Axis, type History, type PaperValue } from "../lib/papers";
import { MarginLine, reachIn, type Reach } from "./MarginLine";
import { Panel } from "./Panel";

/* How a planet's numbers moved from paper to paper: a small picture for each attribute, all on one
   axis of years, a dot for every value that a paper gives. The claims table above it draws the same
   claims by source and says each one's paper in words. Plain SVG, like the other charts. */

const R = 4;
const PLOT = 112;
const TOP = 6;
const BOTTOM = 22;
/** px a character of an axis label takes (--fs-micro). */
const CH = 7;
/** px between two labels under the axis of years. */
const YEAR_GAP = 42;

/** A filled dot for a measurement, a hollow one for a number nobody measured, and for a limit a
    triangle that points to where the true value lies. */
function Mark({ x, y, qualifier }: { x: number; y: number; qualifier?: Qualifier | null }) {
  const name = `strip__dot${qualifier ? " is-hollow" : ""}`;
  if (!isLimit(qualifier)) return <circle className={name} cx={x} cy={y} r={R} />;
  const tip = qualifier === "upper_limit" ? 1 : -1;
  return <path className={name} d={`M${x - 5},${y - 4 * tip}h10l-5,${9 * tip}z`} />;
}

interface Dot extends PaperValue {
  x: number;
  y: number;
  /** the line that shows its margin; null without one */
  line: Reach | null;
}

/** A limit's own margin would be drawn around a value that nobody claims. */
const drawsMargin = (claim: Assertion) => hasMargin(claim) && !isLimit(claim.qualifier);

const COLUMNS = [0, -1, 1];

/** Every value in its place. Those of one year that would hide each other stand side by side, in
    three columns at most, and never closer to another year than to their own: on an axis of forty
    years a dot is as wide as a year. */
function place(values: PaperValue[], x: (year: number) => number, y: (value: number) => number): Dot[] {
  // from the lowest value of a year up: the last dot of each column, and how high its lines reach
  const last = new Map<string, { dot: number; top: number }>();
  const step = Math.min(2 * R, (x(1) - x(0)) / 3);
  return values.map((v) => {
    const at = y(v.value);
    const [low, high] = spanOf(v.claim, v.value);
    const line = drawsMargin(v.claim) ? reachIn([y(high), y(low)], [TOP, TOP + PLOT]) : null;
    const below = (c: number) => last.get(`${v.year} ${c}`) ?? { dot: Infinity, top: Infinity };
    const clear = COLUMNS.filter((c) => below(c).dot - at >= 2 * R);
    // a column where neither the dots nor the lines touch, or else the one where they do the least
    const column =
      clear.find((c) => below(c).top >= (line?.to ?? at + R)) ??
      (clear.length > 0 ? clear : COLUMNS).reduce((a, b) => (below(b).top > below(a).top ? b : a));
    last.set(`${v.year} ${column}`, {
      dot: at,
      top: Math.min(line?.from ?? Infinity, at - R, below(column).top),
    });
    return { ...v, x: x(v.year) + column * step, y: at, line };
  });
}

/** The picture in a sentence. */
function sentence({ group, values }: History, method?: string | null): string {
  const claims = values.map((v) => v.claim);
  const shown = typeof group.resolved === "number" ? ` This page shows ${fmtNum(group.resolved)} first.` : "";
  return (
    `${attributeLabel(group.attribute, method)} in ${references(claims).length} papers from ` +
    `${values[0].year} to ${values[values.length - 1].year}: ${rangeInWords(claims, group.unit)}.${shown}`
  );
}

const LINES = 8;

function tooltip(year: number, dots: Dot[], unit: string | null): string {
  const lines = dots.slice(0, LINES).map((d) => claimLine(d.claim, unit));
  if (dots.length > LINES) lines.push(`and ${dots.length - LINES} more`);
  return `${year}\n${lines.join("\n")}`;
}

interface Drawn extends History {
  axis: Axis;
}

function Plot({ row, method, span, left }: { row: Drawn; method?: string | null; span: [number, number]; left: number }) {
  const [ref, width] = useWidth<HTMLDivElement>(320, 320); // two of them side by side on paper
  const W = Math.max(width, 200);
  const { group, values, axis } = row;
  const [from, to] = span;
  // room for half a label, and for the dots of the first and the last year
  const x = (year: number) => left + 14 + ((year - from) / (to - from)) * (W - left - 30);
  const y = (value: number) => TOP + (1 - axis.at(value)) * PLOT;
  const dots = place(values, x, y);
  const unit = unitLabel(group.unit);
  const years = [...new Set(dots.map((d) => d.year))];
  const perYear = x(from + 1) - x(from);
  return (
    <div className="story-plot" ref={ref}>
      <svg
        className="story-svg"
        width={W}
        height={TOP + PLOT + BOTTOM}
        viewBox={`0 0 ${W} ${TOP + PLOT + BOTTOM}`}
        role="img"
        aria-label={sentence(row, method)}
      >
        {axis.ticks.map((t) => (
          <g key={t.value}>
            <line className="story-grid" x1={left} x2={W} y1={y(t.value)} y2={y(t.value)} />
            <text className="story-axis" x={left - 8} y={y(t.value) + 3.5} textAnchor="end">
              {t.text}
            </text>
          </g>
        ))}
        {yearTicks(from, to, YEAR_GAP / perYear).map((t) => (
          <text key={t} className="story-axis" x={x(t)} y={TOP + PLOT + 16} textAnchor="middle">
            {t}
          </text>
        ))}
        {typeof group.resolved === "number" ? (
          <line className="strip__resolved" x1={left} x2={W} y1={y(group.resolved)} y2={y(group.resolved)} />
        ) : null}
        {dots.map((d, i) => (d.line ? <MarginLine key={i} reach={d.line} at={d.x} upright /> : null))}
        {dots.map((d, i) => (
          <Mark key={i} x={d.x} y={d.y} qualifier={d.claim.qualifier} />
        ))}
        {/* a year's papers in one tooltip, on a target as high as the picture */}
        {years.map((year, i) => {
          const low = Math.max(x(year) - 14, i > 0 ? (x(years[i - 1]) + x(year)) / 2 : 0);
          const high = Math.min(x(year) + 14, i < years.length - 1 ? (x(year) + x(years[i + 1])) / 2 : W);
          return (
            <rect key={year} className="story-hit" x={low} y={0} width={high - low} height={TOP + PLOT + 4}>
              <title>{tooltip(year, dots.filter((d) => d.year === year), unit)}</title>
            </rect>
          );
        })}
      </svg>
    </div>
  );
}

function Key({ rows, lines }: { rows: History[]; lines: boolean }) {
  const kinds = rows.flatMap((r) => r.values.map((v) => v.claim.qualifier ?? null));
  const mark = (qualifier: Qualifier | null) => (
    <svg width={12} height={12} aria-hidden="true">
      <Mark x={6} y={6} qualifier={qualifier} />
    </svg>
  );
  return (
    <>
      <span className="strip-key">
        {lines ? (
          <svg width={12} height={20} aria-hidden="true">
            <line className="chart-margin" x1={6} x2={6} y1={0} y2={20} />
            <Mark x={6} y={10} />
          </svg>
        ) : (
          mark(null)
        )}{" "}
        value from one paper{lines ? ", and its margin" : ""}
      </span>
      {kinds.some((k) => k !== null && !isLimit(k)) ? (
        <span className="strip-key">{mark("calculated")} minimum or estimate</span>
      ) : null}
      {(["upper_limit", "lower_limit"] as const).map((k) =>
        kinds.includes(k) ? (
          <span key={k} className="strip-key">
            {mark(k)} {k === "upper_limit" ? "less than this" : "more than this"}
          </span>
        ) : null,
      )}
      <span className="strip-key">
        <svg width={14} height={10} aria-hidden="true">
          <line className="strip__resolved" x1={0} x2={14} y1={5} y2={5} />
        </svg>
        resolved value
      </span>
    </>
  );
}

/** The panel, or nothing for a planet without a history. `method` is how it was discovered. */
export function PaperYears({ attributes, method }: { attributes: AttributeGroup[]; method?: string | null }) {
  const rows = histories(attributes).map((h): Drawn => {
    const { resolved } = h.group;
    const numbers = h.values.map((v) => v.value);
    const spans = h.values.map((v): [number, number] =>
      drawsMargin(v.claim) ? spanOf(v.claim, v.value) : [v.value, v.value],
    );
    return { ...h, axis: valueAxis(typeof resolved === "number" ? [...numbers, resolved] : numbers, spans) };
  });
  if (rows.length === 0) return null;
  const years = rows.flatMap((r) => r.values.map((v) => v.year));
  const span: [number, number] = [Math.min(...years), Math.max(...years)];
  // one left edge for all of them, so that a year stands at the same place in each
  const left = Math.max(...rows.flatMap((r) => r.axis.ticks.map((t) => t.text.length))) * CH + 10;
  return (
    <Panel title="Paper by paper" meta={`${span[0]} to ${span[1]}`}>
      <p className="hint paper-years__lede">
        How the numbers moved, by the year each paper came out.
      </p>
      <div className="paper-years__key">
        <Key rows={rows} lines={rows.some((r) => r.values.some((v) => drawsMargin(v.claim)))} />
      </div>
      <div className="paper-years">
        {rows.map((row) => {
          const unit = unitLabel(row.group.unit);
          const papers = references(row.values.map((v) => v.claim)).length;
          return (
            <figure key={row.group.attribute} className="paper-years__one">
              <figcaption>
                <span className="label">
                  {attributeLabel(row.group.attribute, method)}
                  {unit ? ` (${unit})` : ""}
                </span>
                <span className="hint">
                  {papers} papers{row.axis.log ? ", log scale" : ""}
                </span>
              </figcaption>
              <Plot row={row} method={method} span={span} left={left} />
            </figure>
          );
        })}
      </div>
    </Panel>
  );
}
