import { expect, it } from "vitest";
import css from "../theme.css?raw";

/** What a rule says, wherever the sheet says it. */
const says = (box: string) =>
  [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)].flatMap(([, boxes, rule]) =>
    boxes.replace(/\/\*[^]*?\*\//g, "").split(",").some((b) => b.trim() === box) ? rule : [],
  );

/** Nobody can scroll on paper: of the fifty hits of a search twelve were printed. And the way back
    leads to the place of the window (useRouteScroll), but in its box the list began again. */
it("has no list that scrolls in a box of its own", () => {
  expect(css.match(/max-height:.*|overflow(-y)?: *(auto|scroll).*/g)).toBeNull();
});

/** On a sheet in landscape Firefox put what followed over the list of movements, where that went on on the
    next one: it had lost its count of the grid. */
it("lets the panel beside a long list go on on the next sheet, in landscape", () => {
  const beside = css.slice(css.indexOf("@media print and (min-width: 901px)"));
  expect(beside).toMatch(/\.grid--2:has\(\.story-bars\) \{\s*display: flow-root/);
  expect(beside).toMatch(/:has\(\.story-bars\) > \* \{\s*float: left;\s*width: calc\(50% - var\(--pad\) \/ 2\)/);
  // else what is left of the second panel goes on at the left
  expect(beside).toMatch(/:has\(\.story-bars\) > \* \+ \* \{\s*float: right/);
});

/** Safari sets no text columns on paper, and goes by the width of its window there: 162 names took ten
    sheets, and the claims beside a drawing stood one word wide. */
it("goes by the sheet and not by the window on paper", () => {
  const paper = css.slice(css.lastIndexOf("@media print {"));
  expect(paper).toMatch(/\.named \{\s*display: grid;\s*grid-template-columns: repeat\(auto-fill, minmax\(min\(220px, 100%\), 1fr\)\)/);
  expect(paper).toMatch(/\.claims__split \{\s*grid-template-columns: minmax\(0, 1fr\)/);
  expect(paper).toMatch(/\.claims__split > \.strip \{\s*grid-area: auto/);
});

/** The share of the false positives was hidden under the next name at every fifth width of the window. */
it("keeps a column of the legend as wide as its longest entry", () => {
  expect(says(".story-mix__key").join()).toMatch(/minmax\(min\(19\.5em, 100%\), 1fr\)[^]*font-size: var\(--fs-xs\)/);
});

/** Contrast themes leave a gradient out, and the page shone through the bar that stays in sight. */
it("gives the top bar a color of its own in a contrast theme", () => {
  const contrast = css.slice(css.indexOf("@media (forced-colors: active)"));
  expect(contrast).toMatch(/\.topbar \{\s*background-color: Canvas/);
});

/** A mistyped address of 72 letters made its page two phones wide. */
it("breaks a long word where a page repeats what it was asked for", () => {
  for (const box of [".state", ".vhead__desc"]) expect(says(box).join()).toContain("overflow-wrap: anywhere");
});
