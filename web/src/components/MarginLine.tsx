/** The line through a dot that shows how far off its value can be: where it begins and ends in the
    picture, and whether it goes on beyond either end. */
export interface Reach {
  from: number;
  to: number;
  more: [boolean, boolean];
}

/** What a picture that ends at `min` and `max` has room for. */
export function reachIn([from, to]: [number, number], [min, max]: [number, number]): Reach {
  // as wide as a line that ends just there, and a rounding error
  const slack = 0.01;
  return { from: Math.max(from, min), to: Math.min(to, max), more: [from < min - slack, to > max + slack] };
}

const TIP = 3;

/** Drawn along x at the height `at`, or `upright` along y. It ends in an arrow where it goes on: cut
    off without a sign, "3.51 ± 1.9" looked like 3.51 ± 0.3. */
export function MarginLine({
  reach: { from, to, more },
  at,
  upright,
  aside,
}: {
  reach: Reach;
  at: number;
  upright?: boolean;
  aside?: boolean;
}) {
  const point = (along: number, across: number) => (upright ? `${across},${along}` : `${along},${across}`);
  const arrow = (end: number, inwards: number) =>
    `M${point(end + inwards, at - TIP)}L${point(end, at)}L${point(end + inwards, at + TIP)}`;
  const arrows = `${more[0] ? arrow(from, TIP) : ""}${more[1] ? arrow(to, -TIP) : ""}`;
  const name = `chart-margin${aside ? " is-aside" : ""}`;
  return (
    <>
      <line
        className={name}
        {...(upright ? { x1: at, x2: at, y1: from, y2: to } : { x1: from, x2: to, y1: at, y2: at })}
      />
      {arrows ? <path className={name} d={arrows} /> : null}
    </>
  );
}
