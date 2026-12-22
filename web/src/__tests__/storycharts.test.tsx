import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { MonthBars, SnapshotSteps } from "../components/StoryCharts";

const month = (m: string, count: number) => ({ month: m, count, partial: false });

describe("the front page's charts", () => {
  it("names the busiest month", () => {
    const html = renderToStaticMarkup(<MonthBars months={[month("2026-10", 3), month("2026-11", 41)]} />);
    expect(html).toContain("The busiest month was November 2026 with 41.");
  });

  it("says so when no candidate was alerted in any month, instead of taking the page down", () => {
    const html = renderToStaticMarkup(<MonthBars months={[month("2026-10", 0), month("2026-11", 0)]} />);
    expect(html).toContain("None was alerted.");
    expect(html).not.toContain("busiest");
  });

  it("can be drawn narrower than it was measured, for paper", () => {
    const point = (date: string, count: number) => ({ date, count, added: null, removed: null });
    for (const chart of [
      <MonthBars months={[month("2026-10", 3)]} />,
      <SnapshotSteps points={[point("2026-07-15", 6300), point("2026-12-22", 6488)]} />,
    ]) {
      const [, width, height] = /<svg[^>]* width="(\d+)" height="(\d+)"/.exec(renderToStaticMarkup(chart)) ?? [];
      expect(renderToStaticMarkup(chart)).toContain(`viewBox="0 0 ${width} ${height}"`);
    }
  });
});
