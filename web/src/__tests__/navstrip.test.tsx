// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter, useNavigate, type NavigateFunction } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import App from "../App";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let go: NavigateFunction;
function Stand() {
  go = useNavigate();
  return <h1>A view</h1>;
}
vi.mock("../api/client", () => ({
  MOCK: false,
  REQUEST_TIMEOUT_MS: 30_000,
  getStats: () => new Promise(() => {}),
}));
vi.mock("../lib/tour", () => ({ endTour: () => {}, maybeAutoStartTour: () => {}, startTour: () => {} }));
vi.mock("../views/Overview", () => ({ Overview: Stand }));
vi.mock("../views/Roman", () => ({ Roman: Stand }));
vi.mock("../views/About", () => ({ About: Stand }));
vi.mock("../views/Target", () => ({ Target: Stand }));

/* jsdom has no layout: a phone's strip is 390px wide, and each of its links 100px. */
const PHONE = 390;
const LINK = 100;
const FADE = 40;
const strip = () => host.querySelector<HTMLElement>(".rail")!;
const box = (left: number, width: number) => ({ left, right: left + width }) as DOMRect;
/** Where the link of the open view stands on the screen. */
const open = () => strip().querySelector(".is-active")!.getBoundingClientRect();

let host: HTMLDivElement;
let root: Root;
beforeEach(() => {
  vi.stubGlobal("scrollTo", () => {});
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
    if (!this.matches(".navlink")) return box(0, PHONE);
    return box([...this.parentElement!.children].indexOf(this) * LINK - strip().scrollLeft, LINK);
  });
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it("shows the open view's name in a phone's strip of views, clear of the fade", async () => {
  await act(async () =>
    root.render(<MemoryRouter initialEntries={["/about"]}><App /></MemoryRouter>),
  );
  await vi.dynamicImportSettled();
  await act(async () => {});
  expect(open().right).toBe(PHONE - FADE);

  // a view that is already in sight moves nothing
  const before = strip().scrollLeft;
  await act(async () => go("/roman"));
  await vi.dynamicImportSettled();
  expect(strip().scrollLeft).toBe(before);

  // a planet's page is none of the views
  await act(async () => go("/target/HAT-P-43%20b"));
  await vi.dynamicImportSettled();
  expect(strip().scrollLeft).toBe(before);

  await act(async () => go("/"));
  await vi.dynamicImportSettled();
  expect(open().left).toBe(0);
});
