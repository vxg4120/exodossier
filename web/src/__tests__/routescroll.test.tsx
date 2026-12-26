// @vitest-environment jsdom
import { act, StrictMode, useLayoutEffect } from "react";
import { createRoot, type Root } from "react-dom/client";
import { Link, MemoryRouter, useNavigate, useParams, type NavigateFunction } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { useApi } from "../hooks/useApi";
import { SAME_PAGE, scrollRule } from "../hooks/useRouteScroll";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

/* jsdom has no layout, so the page is a height and a position. Like a browser, it cuts the
   position to a page that got shorter, and it tells the listeners a frame later. */
const VIEW = 700;
const page = { height: VIEW, y: 0 };
const max = () => Math.max(0, page.height - VIEW);
function moveTo(y: number) {
  const next = Math.min(Math.max(0, y), max());
  if (next === page.y) return;
  page.y = next;
  requestAnimationFrame(() => window.dispatchEvent(new Event("scroll")));
}
function setHeight(height: number) {
  page.height = height;
  moveTo(page.y);
}
const frame = (ms = 17) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));
/** Time for a view to answer, and the frame after it (React renders when act returns). */
const answer = async (ms = 400) => {
  await frame(ms);
  await frame();
};
/** The reader scrolls, and the browser reports it. */
const scrollBy = async (y: number) => {
  moveTo(y);
  await frame();
};

let go: NavigateFunction;
/** A view: a heading, links, and the height it has while it loads. */
function Stand({ title, height }: { title: string; height: number }) {
  go = useNavigate();
  useLayoutEffect(() => setHeight(height), [height]);
  return (
    <>
      <h1>{title}</h1>
      <Link to="/conflicts">all conflicts</Link>
      <Link to="/target/c">planet c</Link>
      <Link to="/target/slow">planet slow</Link>
    </>
  );
}
/** Like a planet's page: it stays mounted between two planets of a star, shows the old one for a
    render, and has a gap for the name until its data are there. The button is a control that would
    outlive the planet. */
function Planet() {
  const { id } = useParams();
  const wait = id === "slow" ? 5_000 : 300;
  const load = () => new Promise<string>((resolve) => setTimeout(() => resolve(`Planet ${id}`), wait));
  const { data } = useApi(load, [id]);
  return (
    <>
      {data ? <Stand title={data} height={2000} /> : <h1 data-arriving />}
      <button>Next</button>
    </>
  );
}

vi.mock("../api/client", () => ({
  MOCK: false,
  REQUEST_TIMEOUT_MS: 30_000,
  getStats: () => new Promise(() => {}),
}));
vi.mock("../lib/tour", () => ({ endTour: () => {}, maybeAutoStartTour: () => {}, startTour: () => {} }));
vi.mock("../views/Overview", () => ({ Overview: () => <Stand title="Overview" height={VIEW} /> }));
vi.mock("../views/Conflicts", () => ({ Conflicts: () => <Stand title="Conflicts" height={888} /> }));
vi.mock("../views/Lightcurves", () => ({ Lightcurves: () => <Stand title="Light curves" height={4783} /> }));
vi.mock("../views/About", () => ({ About: () => <Stand title="About" height={2600} /> }));
vi.mock("../views/Target", () => ({ Target: Planet }));

let host: HTMLDivElement;
let root: Root | null = null;

const mount = async (at: string[]) => {
  root = createRoot(host);
  // StrictMode as in main.tsx: it runs every effect twice when a component mounts
  await act(async () =>
    root!.render(<StrictMode><MemoryRouter initialEntries={at}><App /></MemoryRouter></StrictMode>),
  );
  await vi.dynamicImportSettled();
  await frame();
};
const unmount = async () => {
  await act(async () => root?.unmount());
  root = null;
};
const navigate = async (to: string | number) => {
  await act(async () => (typeof to === "number" ? go(to) : go(to)));
  await vi.dynamicImportSettled();
};
const follow = async (text: string) => {
  const link = [...host.querySelectorAll<HTMLElement>("main a, .rail a")].find((a) => a.textContent!.includes(text))!;
  link.focus();
  await act(async () => link.click());
  await vi.dynamicImportSettled();
  await frame();
};
const loadedBy = (type: string) =>
  Object.defineProperty(performance, "getEntriesByType", { configurable: true, value: () => [{ type }] });

beforeEach(() => {
  vi.useFakeTimers();
  sessionStorage.clear();
  Object.assign(page, { height: VIEW, y: 0 });
  Object.defineProperty(window, "innerHeight", { configurable: true, value: VIEW });
  Object.defineProperty(window, "scrollY", { configurable: true, get: () => page.y });
  Object.defineProperty(document.documentElement, "scrollHeight", { configurable: true, get: () => page.height });
  window.scrollTo = ((_x: number, y: number) => moveTo(y)) as typeof window.scrollTo;
  Element.prototype.scrollIntoView = () => {};
  // everything in the document counts as drawn
  Element.prototype.getClientRects = function () {
    return (this.isConnected ? [{}] : []) as unknown as DOMRectList;
  };
  loadedBy("navigate");
  host = document.createElement("div");
  document.body.append(host);
});
afterEach(async () => {
  await unmount();
  host.remove();
  vi.useRealTimers();
});

/** What a route change does to the window: a link opens the next page at its top, a change on the
    same page moves nothing, and Back returns. */
describe("scrollRule", () => {
  it("opens another page at the top, another planet's too", () => {
    expect(scrollRule("PUSH", "/", "/conflicts")).toBe("top");
    expect(scrollRule("PUSH", "/conflicts", "/target/601")).toBe("top");
    expect(scrollRule("PUSH", "/target/601", "/target/602")).toBe("top");
    expect(scrollRule("REPLACE", "/target/601", "/target/HAT-P-43%20b")).toBe("top");
  });
  it("stays for a change of the query", () => {
    expect(scrollRule("PUSH", "/conflicts", "/conflicts")).toBe("stay");
    expect(scrollRule("PUSH", "/roman/", "/roman")).toBe("stay");
    expect(scrollRule("REPLACE", "/search", "/search")).toBe("stay");
  });
  it("returns on every step through the history", () => {
    expect(scrollRule("POP", "/conflicts", "/")).toBe("return");
    expect(scrollRule("POP", "/target/602", "/target/601")).toBe("return");
    expect(scrollRule("POP", "/conflicts", "/conflicts")).toBe("return");
  });
});

describe("the window across navigations", () => {
  it("opens a followed link at the top", async () => {
    await mount(["/"]);
    setHeight(5_754);
    await scrollBy(4_500);
    await follow("all conflicts");
    expect(host.querySelector("h1")!.textContent).toBe("Conflicts");
    expect(window.scrollY).toBe(0);
  });

  // 4,500 and not 188: the next page had already cut the window to its own height
  it("goes back to the place that was left, once the page is tall enough", async () => {
    await mount(["/"]);
    setHeight(5_754);
    await scrollBy(4_500);
    await follow("all conflicts");
    await navigate(-1);
    await frame(400);
    expect(window.scrollY).toBe(0); // the panels are still loading
    setHeight(5_754);
    await frame();
    expect(window.scrollY).toBe(4_500);
  });

  it("finds the place again when a panel above it lands late", async () => {
    await mount(["/"]);
    setHeight(5_754);
    await scrollBy(2_000);
    await follow("all conflicts");
    await navigate(-1);
    setHeight(4_600);
    await frame();
    expect(window.scrollY).toBe(2_000);
    // the browser keeps what is on screen in place, so the late panel pushes the window down
    page.height = 5_754;
    moveTo(3_154);
    await frame(34);
    expect(window.scrollY).toBe(2_000);
  });

  it("counts a page that came back a few lines shorter as tall enough", async () => {
    await mount(["/"]);
    setHeight(5_754);
    await scrollBy(5_054); // its very end
    await follow("all conflicts");
    await navigate(-1);
    setHeight(5_720);
    await frame();
    expect(window.scrollY).toBe(5_020);
  });

  // a search being typed, or a view that rewrites its own address as it opens
  it("goes on returning when the address of the page is only rewritten", async () => {
    await mount(["/"]);
    setHeight(5_754);
    await scrollBy(4_500);
    await follow("all conflicts");
    await navigate(-1);
    await act(async () => go("/?day=today", { replace: true }));
    setHeight(5_754);
    await frame();
    expect(window.scrollY).toBe(4_500);
  });

  it("lets go of the place after about two seconds", async () => {
    await mount(["/"]);
    setHeight(5_754);
    await scrollBy(4_500);
    await follow("all conflicts");
    await navigate(-1);
    await frame(2_300);
    setHeight(5_754);
    await frame(100);
    expect(window.scrollY).toBe(0);
  });

  it("lets go of the place as soon as the reader scrolls", async () => {
    for (const sign of [
      new WheelEvent("wheel", { deltaY: 120 }),
      new KeyboardEvent("keydown", { key: "PageDown" }),
      new Event("touchmove"),
      new Event("pointerdown"),
    ]) {
      await mount(["/"]);
      setHeight(5_754);
      await scrollBy(4_500);
      await follow("all conflicts");
      await navigate(-1);
      window.dispatchEvent(sign);
      setHeight(5_754);
      await frame(100);
      expect(window.scrollY).toBe(0);
      await unmount();
    }
  });

  // a trackpad's swipe back keeps sending sideways wheel events to the page it opened
  it("does not take a sideways swipe, or a letter, for a scroll", async () => {
    await mount(["/"]);
    setHeight(5_754);
    await scrollBy(4_500);
    await follow("all conflicts");
    await navigate(-1);
    window.dispatchEvent(new WheelEvent("wheel", { deltaX: -40, deltaY: 2 }));
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "Alt" }));
    setHeight(5_754);
    await frame();
    expect(window.scrollY).toBe(4_500);
  });

  it("keeps the place of a page that was left again before it had loaded", async () => {
    await mount(["/"]);
    setHeight(5_754);
    await scrollBy(4_500);
    await follow("all conflicts");
    await navigate(-1);
    await frame();
    await navigate(1);
    await navigate(-1);
    setHeight(5_754);
    await frame();
    expect(window.scrollY).toBe(4_500);
  });

  it("moves nothing for a page or a tab of a list", async () => {
    await mount(["/lightcurves"]);
    await scrollBy(3_600);
    await navigate("/lightcurves?page=2");
    await frame(100);
    expect(window.scrollY).toBe(3_600);
    await navigate("/lightcurves?cohort=gold_fp");
    await frame(100);
    expect(window.scrollY).toBe(3_600);
  });

  it("returns after a reload, but not on a fresh visit to the same address", async () => {
    const leaveAndLoad = async (type: string) => {
      await mount(["/lightcurves"]);
      await scrollBy(3_600);
      window.dispatchEvent(new Event("pagehide"));
      await unmount();
      Object.assign(page, { height: VIEW, y: 0 });
      loadedBy(type);
      await mount(["/lightcurves"]);
      const y = window.scrollY;
      await unmount();
      return y;
    };
    expect(await leaveAndLoad("reload")).toBe(3_600);
    expect(await leaveAndLoad("navigate")).toBe(0);
  });

  // a dossier takes the planet's own address once it has arrived (useTarget)
  it("goes on with a return when the page gets another address on the way", async () => {
    await mount(["/target/a"]);
    await answer();
    await scrollBy(900);
    await follow("all conflicts");
    await navigate(-1);
    expect(window.scrollY).toBe(0); // the planet is still loading
    await act(async () => go("/target/A", { replace: true, state: SAME_PAGE }));
    await answer();
    expect(window.scrollY).toBe(900);
    // and the place is kept under the new address
    await follow("all conflicts");
    await navigate(-1);
    await answer();
    expect(window.scrollY).toBe(900);
  });

  it("takes the scroll over from the browser", async () => {
    window.history.scrollRestoration = "auto";
    await mount(["/"]);
    expect(window.history.scrollRestoration).toBe("manual");
  });
});

/** The link that was followed is gone with its page, so the new heading takes the focus. */
describe("the focus after a followed link", () => {
  const focused = () => document.activeElement!.textContent;

  it("goes to the heading of the new page, without scrolling", async () => {
    await mount(["/"]);
    await follow("all conflicts");
    expect(document.activeElement!.tagName).toBe("H1");
    expect(focused()).toBe("Conflicts");
    expect(document.activeElement!.getAttribute("tabindex")).toBe("-1");
    expect(window.scrollY).toBe(0);
  });

  it("stays on a link of the rail, which is still there", async () => {
    await mount(["/"]);
    await follow("Conflicts");
    await frame(500);
    expect(document.activeElement!.className).toContain("navlink");
    expect(focused()).toContain("Conflicts");
  });

  // the colophon is drawn under every page: its link is still there too, thousands of pixels down
  it("goes to the heading from a link of the colophon", async () => {
    await mount(["/"]);
    await follow("about & methodology");
    expect(focused()).toBe("About");
  });

  // the view stays mounted, and its old heading goes one render after the address has changed
  it("waits for the heading of the next planet, and never lands on the old one", async () => {
    await mount(["/target/a"]);
    await answer();
    const headings: string[] = [];
    host.addEventListener("focusin", (e) => {
      if (e.target instanceof HTMLHeadingElement) headings.push(e.target.textContent!);
    });
    await navigate("/target/b"); // a click on the map: nothing had the focus
    await answer();
    await follow("planet c"); // a link: it had the focus, and goes with the planet
    await answer();
    expect(focused()).toBe("Planet c");
    expect(headings).toEqual(["Planet b", "Planet c"]);
  });

  it("goes to a heading that takes five seconds to come, and only once", async () => {
    await mount(["/"]);
    await follow("planet slow");
    await answer(4_900);
    expect(document.activeElement).toBe(document.body);
    await answer(200);
    expect(focused()).toBe("Planet slow");
    await frame();
    // a click on the text of the page takes the focus away, and it stays away
    (document.activeElement as HTMLElement).blur();
    await answer(1_000);
    expect(document.activeElement).toBe(document.body);
  });

  it("stays on a control that outlives the planet, for as long as it is there", async () => {
    await mount(["/target/a"]);
    await answer();
    const next = [...host.querySelectorAll("button")].find((b) => b.textContent === "Next")!;
    next.focus();
    await navigate("/target/b");
    await answer();
    expect(host.querySelector("h1")!.textContent).toBe("Planet b");
    expect(document.activeElement).toBe(next);
    next.remove(); // a moment after the address has changed
    await frame();
    expect(focused()).toBe("Planet b");
  });

  it("does not take it from a field the reader has moved into", async () => {
    await mount(["/target/a"]);
    await answer();
    await navigate("/target/b");
    const field = document.createElement("input");
    host.querySelector("main")!.append(field);
    field.focus();
    await answer();
    expect(document.activeElement).toBe(field);
  });
});
