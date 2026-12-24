// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { Pager, pastTheEnd } from "../components/DataTable";
import { Async } from "../components/States";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const noop = () => {};

/** What a pager on this page asks for when its Prev and then its Next are pressed. */
function presses(offset: number, total: number, shown: number): [prev: number[], next: number[]] {
  let asked: number[] = [];
  const host = document.createElement("div");
  const root = createRoot(host);
  act(() =>
    root.render(<Pager offset={offset} limit={40} total={total} shown={shown} onOffset={(n) => asked.push(n)} />),
  );
  const press = (button: Element) => {
    asked = [];
    act(() => (button as HTMLElement).click());
    return asked;
  };
  const [prev, next] = [...host.querySelectorAll("button")].map(press);
  act(() => root.unmount());
  return [prev, next];
}

/** The pager prints the range this page really covers; a page past the end (the list shrank
    since it was counted) says so instead of an inverted "41–40". */
describe("Pager", () => {
  it("ends the range where the page ends", () => {
    const html = renderToStaticMarkup(
      <Pager offset={40} limit={40} total={3274} shown={40} onOffset={noop} />,
    );
    expect(html).toContain("41–80 of 3,274");
  });
  it("names an empty page instead of printing an inverted range", () => {
    const html = renderToStaticMarkup(
      <Pager offset={40} limit={40} total={3274} shown={0} onOffset={noop} />,
    );
    expect(html).toContain("nothing on this page · 3,274 total");
    expect(html).not.toContain("41–40");
  });
  // an address can name a page past the end, and the rows of a page that is loading are not counted
  it("names it while it is still loading too", () => {
    const html = renderToStaticMarkup(<Pager offset={3560} limit={40} total={34} onOffset={noop} />);
    expect(html).toContain("nothing on this page · 34 total");
    expect(html).toContain('aria-disabled="true">Next ›');
  });
  it("prints 0–0 of 0 for an empty list", () => {
    const html = renderToStaticMarkup(<Pager offset={0} limit={40} total={0} shown={0} onOffset={noop} />);
    expect(html).toContain("0–0 of 0");
  });
  // the Prev just pressed to reach page one stays focusable while it goes inert: a control
  // disabled under the keyboard focus drops it to the body
  it("marks the end buttons aria-disabled, never disabled", () => {
    const first = renderToStaticMarkup(<Pager offset={0} limit={40} total={60} shown={40} onOffset={noop} />);
    expect(first).toContain('aria-disabled="true">‹ Prev');
    expect(first).toContain('<button class="btn">Next ›');
    expect(first).not.toContain(" disabled");
    const last = renderToStaticMarkup(<Pager offset={40} limit={40} total={60} shown={20} onOffset={noop} />);
    expect(last).toContain('<button class="btn">‹ Prev');
    expect(last).toContain('aria-disabled="true">Next ›');
  });
  // an aria-disabled button is still focusable and still fires onClick, so the handlers carry
  // the guard the disabled attribute used to provide
  it("ignores activation of an inert end button", () => {
    expect(presses(0, 60, 40)).toEqual([[], [40]]);
    expect(presses(40, 60, 20)).toEqual([[0], []]);
  });
  // a page number out of an old link can lie far past the end of a list that has shrunk
  it("goes back from past the end to the last page that has rows", () => {
    const back = (offset: number, total: number) => presses(offset, total, 0)[0];
    expect(back(3560, 34)).toEqual([0]);
    expect(back(3560, 170)).toEqual([160]);
    expect(back(160, 160)).toEqual([120]);
    expect(back(160, 0)).toEqual([0]);
  });
  it("names a page past the end only when the list still has rows", () => {
    expect(pastTheEnd(0, 3274)).toBe(true);
    expect(pastTheEnd(0, 0)).toBe(false);
    expect(pastTheEnd(40, 3274)).toBe(false);
  });
  it("makes Next inert on a page past the end", () => {
    const html = renderToStaticMarkup(<Pager offset={40} limit={40} total={3274} shown={0} onOffset={noop} />);
    expect(html).toContain('aria-disabled="true">Next ›');
    expect(html).toContain('<button class="btn">‹ Prev');
  });
});

/** A list refetching with useApi's `keep` stays on screen, dimmed and marked busy, so the pager
    that asked for the next page is never unmounted under the keyboard focus. */
describe("Async with a kept list", () => {
  const list = (rows: string[]) => (
    <ul>
      {rows.map((r) => (
        <li key={r}>{r}</li>
      ))}
    </ul>
  );
  it("keeps the previous rows mounted inside a busy wrapper while reloading", () => {
    const state = { data: ["row-a", "row-b"], loading: true, error: null, reload: noop, keep: true };
    const html = renderToStaticMarkup(<Async state={state}>{list}</Async>);
    expect(html).toContain('<div class="reloading" aria-busy="true">');
    expect(html).toContain("<li>row-a</li>");
  });
  it("renders the same wrapper, no longer busy, once the page lands (no remount under focus)", () => {
    const state = { data: ["row-a"], loading: false, error: null, reload: noop, keep: true };
    const html = renderToStaticMarkup(<Async state={state}>{list}</Async>);
    expect(html).toBe("<div><ul><li>row-a</li></ul></div>");
  });
  it("adds no wrapper to a one-shot fetch", () => {
    const state = { data: ["row-a"], loading: false, error: null, reload: noop };
    const html = renderToStaticMarkup(<Async state={state}>{list}</Async>);
    expect(html).toBe("<ul><li>row-a</li></ul>");
  });
  it("shows the loader, not a wrapper, when there is nothing to keep yet", () => {
    const state = { data: null, loading: true, error: null, reload: noop, keep: true };
    const html = renderToStaticMarkup(<Async state={state}>{list}</Async>);
    expect(html).not.toContain("reloading");
    expect(html).toContain("state--loading");
  });
});
