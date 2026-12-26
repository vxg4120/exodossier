// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { Link, MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { endTour } from "../lib/tour";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// What the Overview has so far, and the code of a view that is still on its way.
const { overview, code } = vi.hoisted(() => {
  let arrive = () => {};
  const loaded = new Promise<void>((resolve) => (arrive = resolve));
  return { overview: { ready: true }, code: { loaded, arrive } };
});
vi.mock("../api/client", () => ({
  MOCK: false,
  REQUEST_TIMEOUT_MS: 30_000,
  getStats: () => new Promise(() => {}),
}));
vi.mock("../views/Overview", () => ({
  Overview: () => (
    <>
      <h1>What’s new</h1>
      {overview.ready ? <p data-tour="stats">stats</p> : null}
      <p data-tour="dramatic">
        <Link to="/target/4728">Kepler-1517 b</Link>
      </p>
      <Link to="/followup">follow-up</Link>
    </>
  ),
}));
vi.mock("../views/Target", () => ({ Target: () => <h1>Kepler-1517 b, a target</h1> }));
vi.mock("../views/FollowUp", async () => {
  await code.loaded;
  return { FollowUp: () => <h1>Follow-up</h1> };
});

let host: HTMLDivElement;
let root: Root;
const pass = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));
const open = async (at = "/") => {
  window.history.replaceState(null, "", at); // the tour looks at the browser's address
  await act(async () => root.render(<MemoryRouter initialEntries={[at]}><App /></MemoryRouter>));
  await vi.dynamicImportSettled();
  await pass(0);
};
const popovers = () => [...document.querySelectorAll(".driver-popover")];
/** The step on screen, as in "3 / 6", or null when no tour is open. */
const step = () => document.querySelector(".driver-popover-progress-text")?.textContent ?? null;
const title = () => document.querySelector(".driver-popover-title")?.textContent;
const click = async (selector: string) => {
  await act(async () => document.querySelector<HTMLElement>(selector)!.click());
  await pass(600); // one step moves to the next in 400 ms
};
const help = ".topbar__help";
const next = ".driver-popover-next-btn";
const planet = '[data-tour="dramatic"] a';

beforeEach(() => {
  vi.useFakeTimers();
  localStorage.clear();
  overview.ready = true;
  window.matchMedia = (() => ({ matches: false })) as unknown as typeof window.matchMedia;
  window.scrollTo = () => {};
  Element.prototype.scrollIntoView = () => {};
  // jsdom has no layout: everything in the document counts as drawn
  Element.prototype.getClientRects = function () {
    return (this.isConnected ? [{}] : []) as unknown as DOMRectList;
  };
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  endTour();
  host.remove();
  vi.useRealTimers();
});

/** Step 3 says "Click one to see who said what", so a click on the page it lies over has to work,
    and the page that opens must not stay behind the overlay. */
describe("the tour and the page it points at", () => {
  it("is gone once the planet of step 3 is opened, and its heading has the focus", async () => {
    localStorage.setItem("exo_tour_done", "1");
    await open();
    document.querySelector<HTMLElement>(help)!.focus();
    await click(help);
    await click(next);
    await click(next);
    expect(step()).toBe("3 / 6");
    expect(document.body.className).toContain("driver-active");
    // not every browser focuses a link that is clicked: the focus is still on the tour's own button
    expect(document.activeElement!.closest(".driver-popover")).not.toBeNull();
    await click(planet);
    expect(host.querySelector("h1")!.textContent).toBe("Kepler-1517 b, a target");
    expect(popovers()).toHaveLength(0);
    expect(document.querySelector(".driver-overlay")).toBeNull();
    expect(document.body.className).toBe("");
    expect(document.activeElement).toBe(host.querySelector("h1"));
  });

  it("is opened again in place of the one that is still open", async () => {
    localStorage.setItem("exo_tour_done", "1");
    await open();
    await click(help);
    await click(next);
    await click(help);
    expect(popovers()).toHaveLength(1);
    expect(step()).toBe("1 / 6");
    expect(document.querySelectorAll(".driver-overlay")).toHaveLength(1);
  });
});

describe("the tour started from another page", () => {
  it("leaves out the two steps about the Overview's panels", async () => {
    await open("/target/4728");
    await click(help);
    expect([step(), title()]).toEqual(["1 / 4", "Welcome to ExoDossier"]);
    await click(next);
    expect([step(), title()]).toEqual(["2 / 4", "Where to go"]);
    await click(next);
    expect([step(), title()]).toEqual(["3 / 4", "Follow-up"]);
  });
});

describe("the tour on a phone", () => {
  /* jsdom has no layout: the strip of views is 390px wide and each of its nine links 100px, and
     to scroll one of its parts into view is to scroll the strip. */
  const PHONE = 390;
  const strip = () => host.querySelector<HTMLElement>(".rail")!;
  const place = (el: Element): [left: number, width: number] => {
    if (el.matches(".rail__nav")) return [-strip().scrollLeft, 900];
    if (!el.matches(".navlink")) return [0, PHONE];
    return [[...el.parentElement!.children].indexOf(el) * 100 - strip().scrollLeft, 100];
  };
  /** The views whose whole name is on the screen. */
  const inSight = () =>
    [...strip().querySelectorAll(".navlink")]
      .filter((link) => place(link)[0] >= 0 && place(link)[0] + 100 <= PHONE)
      .map((link) => link.querySelector(".navlink__name")!.textContent);

  beforeEach(() => {
    window.matchMedia = (() => ({ matches: true })) as unknown as typeof window.matchMedia;
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
      const [left, width] = place(this);
      return { x: left, y: 0, left, right: left + width, top: 0, bottom: 48, width, height: 48 } as DOMRect;
    });
    Element.prototype.scrollIntoView = function () {
      const [left, width] = place(this);
      if (this.closest(".rail__nav")) strip().scrollLeft += left + width / 2 - PHONE / 2;
    };
  });
  afterEach(() => vi.restoreAllMocks());

  it("shows the views it tells about, and at its end the one that is open", async () => {
    localStorage.setItem("exo_tour_done", "1");
    await open();
    await click(help);
    for (const nth of [2, 3, 4]) {
      await click(next);
      expect(step()).toBe(`${nth} / 6`);
    }
    expect(title()).toBe("Where to go");
    expect(inSight()).toEqual(["Overview", "Search", "Conflicts"]);
    await click(next);
    expect(title()).toBe("Follow-up");
    expect(inSight()).toEqual(["Light curves", "Follow-up", "Famous planets"]);
    await click(next);
    await click(next);
    expect(step()).toBeNull();
    expect(inSight()).toEqual(["Overview", "Search", "Conflicts"]);
  });
});

/** The library focuses the first button of a step, which closes the tour, and at the end it gives
    the focus to a button of the step before, which is gone. */
describe("the tour with the keyboard alone", () => {
  it.each([["Done", 5, next], ["the × of a later step", 2, ".driver-popover-close-btn"]])(
    "has the focus on Next, and gives it back to the ? after %s",
    async (_, steps, end) => {
      localStorage.setItem("exo_tour_done", "1");
      await open();
      document.querySelector<HTMLElement>(help)!.focus();
      await click(help);
      expect(document.activeElement).toBe(document.querySelector(next));
      for (let i = 0; i < steps; i++) await click(next);
      expect(document.activeElement).toBe(document.querySelector(next));
      await click(end);
      expect(step()).toBeNull();
      expect(document.activeElement).toBe(document.querySelector(help));
    },
  );
});

describe("the tour of a first visit", () => {
  it("starts by itself once, when the page has its panels", async () => {
    await open();
    await pass(200);
    expect(step()).toBe("1 / 6");
    await click(".driver-popover-close-btn");
    expect(step()).toBeNull();
    await act(async () => root.unmount());
    root = createRoot(host);
    await open();
    await pass(200);
    expect(step()).toBeNull();
  });

  it("does not start over when the visitor has opened it while the page was loading", async () => {
    overview.ready = false;
    await open();
    await click(help);
    await click(next);
    expect(step()).toBe("2 / 6");
    host.querySelector("h1")!.setAttribute("data-tour", "stats"); // the panel arrives
    await pass(1_000);
    expect(popovers()).toHaveLength(1);
    expect(step()).toBe("2 / 6");
  });

  // the Overview stays in the document, hidden, while the code of the next page loads
  it("does not start over the next page when the visitor has left in the meantime", async () => {
    overview.ready = false;
    await open();
    await act(async () => [...host.querySelectorAll("a")].find((a) => a.textContent === "follow-up")!.click());
    host.querySelector("h1")!.setAttribute("data-tour", "stats");
    await pass(1_000);
    expect(host.textContent).toContain("Loading view");
    expect(step()).toBeNull();
    await act(async () => {
      code.arrive();
      await vi.dynamicImportSettled();
    });
    await pass(1_000);
    expect(host.querySelector("h1")!.textContent).toBe("Follow-up");
    expect(step()).toBeNull();
  });
});

/** The library calls the thing it points at a button with something open, whatever it is. */
it("says nothing false of the panel that a step points at", async () => {
  localStorage.setItem("exo_tour_done", "1");
  await open();
  await click(help);
  const claims = () => [...document.querySelectorAll("[aria-expanded], [aria-haspopup]")];
  expect(step()).toMatch(/^1 /);
  expect(claims()).toEqual([]);
  await click(next);
  expect(document.querySelector('[data-tour="stats"]')!.className).toContain("driver-active-element");
  expect(claims()).toEqual([]);
});
