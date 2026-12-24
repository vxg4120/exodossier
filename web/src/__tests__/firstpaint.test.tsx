// @vitest-environment jsdom
import { act, Suspense } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import table from "../../public/seo-routes.json";
import App from "../App";
import { getAttribution, getRoman, REQUEST_TIMEOUT_MS } from "../api/client";
import famous from "../api/fixtures/famous.json";
import roman from "../api/fixtures/roman.json";
import stats from "../api/fixtures/stats.json";
import stories from "../api/fixtures/stories.json";
import targets from "../api/fixtures/targets.json";
import type { FirstPaint } from "../firstPaint";
import { fmtInt } from "../lib/format";
import { lazyView } from "../lib/lazyView";
import { takeOver } from "../lib/takeOver";
import { PAGES } from "../pages";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const NAME = "{name}";

/** What the build writes down, made as the build makes it: where there is no window. */
let drawn: FirstPaint[];
/** The view of each page, and what is in the file that the page names. */
const views: Record<string, { view: unknown; file: object }> = {};
beforeAll(async () => {
  // the views of this app, before another one is made for the drawing
  for (const [path, { View, file }] of Object.entries(PAGES)) {
    const { default: view } = (await View.load()) as { default: unknown };
    views[path] = { view, file: await import(`../views/${file}.tsx`) };
  }
  vi.stubGlobal("window", undefined);
  vi.resetModules();
  // that a layout effect does nothing in a drawing, which is as it should be
  const said = vi.spyOn(console, "error").mockImplementation(() => {});
  const { firstPaints } = await import("../firstPaint");
  drawn = await firstPaints();
  for (const [text] of said.mock.calls) expect(text).toContain("useLayoutEffect does nothing on the server");
  said.mockRestore();
  vi.unstubAllGlobals();
}, 60_000);
const page = (path: string) => drawn.find((p) => p.path === path)!;

/** An address of each page. */
const PARTS: Record<string, string> = { id: "55%20Cnc%20e" };
const fill = (text: string) => text.replace(/:(\w+)/g, (_, part: string) => PARTS[part]);
const at = (path: string) => (path === "*" ? "/nothing/here" : fill(path));

/** The page as it looks. A browser writes a style in its own way. Where two pieces of a sentence meet
    there is a comment in the drawing, and in the app nothing that its HTML would show: a mark says so
    of both, for a line can break differently at such a place. The clock has no time before the app is
    there. */
function looks(page: string | Element): string {
  const el = document.createElement("div");
  if (typeof page === "string") el.innerHTML = page;
  else el.append(...page.cloneNode(true).childNodes);
  const pieces = document.createTreeWalker(el, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_COMMENT);
  const found: CharacterData[] = [];
  while (pieces.nextNode()) found.push(pieces.currentNode as CharacterData);
  for (const piece of found) {
    if (piece instanceof Comment || !piece.data) piece.remove();
    else if (piece.previousSibling instanceof Text) piece.before("¦");
  }
  for (const styled of el.querySelectorAll<HTMLElement>("[style]")) {
    const own = styled.style.cssText;
    styled.setAttribute("style", own);
  }
  return el.innerHTML.replace(/\d{4}-\d\d-\d\d \d\d:\d\d:\d\d/, "····-··-·· ··:··:··");
}

/** A request without an answer for as long as the test runs. The app shares one of them while it is
    under way (getStats), so it must not stay so for the next test. */
const never = () => {
  const answer = new Promise<Response>((_, reject) => open.push(reject));
  answer.catch(() => {}); // whoever waits for it hears of it all the same
  return answer;
};
const open: ((why: Error) => void)[] = [];

let host: HTMLDivElement;
let root: Root;
beforeEach(() => {
  vi.stubGlobal("scrollTo", () => {});
  vi.stubGlobal("fetch", never);
  Element.prototype.scrollIntoView = () => {}; // jsdom has none
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  vi.stubGlobal("fetch", () => Promise.reject(new Error("the test is over")));
  await act(async () => open.splice(0).forEach((end) => end(new Error("the test is over"))));
  host.remove();
  delete window.firstData;
  delete window.firstPress;
  delete globalThis.firstName;
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});
const app = (address: string) => (
  <MemoryRouter initialEntries={[address]}>
    <App />
  </MemoryRouter>
);

describe("the pages", () => {
  it("are those of the server's route table", () => {
    expect(Object.keys(PAGES).sort()).toEqual(table.routes.map((r) => r.pattern).sort());
  });

  it.each(Object.keys(PAGES))("%s names the file that its view is in", (path) => {
    expect(Object.values(views[path].file)).toContain(views[path].view);
  });
});

describe("a view", () => {
  it("is there in the same moment once it has been loaded", async () => {
    const View = lazyView(async () => () => <p>there</p>);
    await View.load();
    act(() => root.render(<View />)); // with no fallback: one that waited would throw
    expect(host.textContent).toBe("there");
  });

  it("is loaded when it is opened, if nobody has done it before", async () => {
    const View = lazyView(async () => () => <p>there</p>);
    await act(async () => root.render(<Suspense fallback="not yet" children={<View />} />));
    expect(host.textContent).toBe("there");
  });
});

describe("what the build draws", () => {
  it.each(Object.keys(PAGES))("is what the app shows first at %s", async (path) => {
    const { html } = page(path);
    await act(async () => root.render(app(at(path))));
    const shown = looks(host);
    // a name is in the drawing where the server knows one, and the app has not been told any here
    const gap =
      '<h1 class="$1" data-arriving="true"><span class="skeleton__row skeleton__row--name" aria-hidden="true"></span></h1>';
    const without = html
      .replace(/<h1 class="([^"]*)">\{name\}<\/h1>/, gap)
      .replace(NAME, at(path));
    expect(shown).toBe(looks(without));
    expect(shown).not.toContain("Loading view");
  });

  it("has a place for the name exactly where the server has one to put there", () => {
    const named = drawn.filter((p) => p.html.includes(NAME));
    expect(named.map((p) => p.path)).toEqual(["/target/:id", "*"]);
    for (const p of named) expect(p.html.split(NAME)).toHaveLength(2);
  });

  it("tells nothing of the address it was drawn at", () => {
    for (const p of drawn) expect(p.html).not.toMatch(/\/no\/such|target\/1"/);
  });

  it("brings a phone's strip of views to the open one, by itself", () => {
    const box = (left: number, right: number) => ({ getBoundingClientRect: () => ({ left, right }) });
    const strip = { ...box(0, 390), scrollLeft: 0, querySelector: () => box(600, 700) };
    // the text of it, run where nothing of the app is at hand
    new Function("document", page("/").settle)({ querySelector: () => strip });
    expect(strip.scrollLeft).toBe(700 + 40 - 390); // clear of the fade over the strip's end
  });
});

describe("the name of what a page is about", () => {
  // the page's own address, so with an app that starts there
  it.each([
    ["/target/trappist-1e", "TRAPPIST-1 e"],
    ["/target/x", "Barnard & <Co> b"],
  ])("is what the server calls it, at %s", async (address, name) => {
    window.history.replaceState(null, "", address);
    globalThis.firstName = name;
    vi.resetModules();
    const react = await import("react");
    const { createRoot } = await import("react-dom/client");
    const { BrowserRouter } = await import("react-router-dom");
    const { default: App } = await import("../App");
    const pages = await import("../pages");
    await pages.pageAt(address).View.load();
    const own = createRoot(host.appendChild(document.createElement("div")));
    react.act(() =>
      own.render(
        <BrowserRouter>
          <App />
        </BrowserRouter>,
      ),
    );
    expect(host.querySelector("h1")!.textContent).toBe(name);
    const escaped = name.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;");
    const { html } = page("/target/:id");
    expect(looks(host.firstElementChild!)).toBe(looks(html.replace(NAME, escaped)));
    await react.act(async () => own.unmount());
    window.history.replaceState(null, "", "/");
  });
});

describe("what the page asks for ahead", () => {
  // Roman's list of planets is part of what comes with its numbers
  const answers: Record<string, unknown> = { "/api/roman": roman.summary };
  /** What a page asks for besides, and why that can wait. */
  const later: Record<string, string[]> = {
    "/target/:id": ["/api/planets/famous"], // for a link beside the heading
    "/roman": ["/api/roman/sky"], // as long as all scripts together, and drawn further down
  };

  it.each(Object.keys(PAGES))("is what %s asks for first", async (path) => {
    const fetched: string[] = [];
    vi.stubGlobal("fetch", (url: string) => {
      fetched.push(url);
      return never();
    });
    const ahead = page(path).asks.map(fill);
    window.firstData = Object.fromEntries(
      ahead.map((url) => [url, url in answers ? Promise.resolve(Response.json(answers[url])) : never()]),
    );
    await act(async () => root.render(app(at(path))));
    await act(async () => {});
    expect(Object.keys(window.firstData)).toEqual([]); // every answer has been taken
    expect(fetched).toEqual(later[path] ?? []);
  });
});

/** The API with these answers; the others are on their way. */
const api = (answers: Record<string, () => Response>) =>
  vi.stubGlobal("fetch", (url: string) => (url in answers ? Promise.resolve(answers[url]()) : never()));

describe("the frame around every page", () => {
  it("leads to the pages that there are, and marks the open one", async () => {
    await act(async () => root.render(app("/papers")));
    const links = [...host.querySelectorAll(".rail a")];
    // every page but a planet's and the one that is not there
    expect(links.map((a) => a.getAttribute("href")).sort()).toEqual(
      Object.keys(PAGES).filter((path) => !/[:*]/.test(path)).sort(),
    );
    const open = links.filter((a) => a.matches(".is-active"));
    expect(open.map((a) => a.getAttribute("href"))).toEqual(["/papers"]);
  });

  it("shows each figure under its own name", async () => {
    api({ "/api/stats": () => Response.json(stats) });
    await act(async () => root.render(app("/search")));
    const text = (tile: Element, part: string) => tile.querySelector(part)!;
    expect(
      [...host.querySelectorAll(".tele")].map((tile) => [
        text(tile, ".tele__k").textContent,
        text(tile, ".tele__v").getAttribute("title"),
      ]),
    ).toEqual([
      ["candidates", fmtInt(stats.candidates)],
      ["host stars", fmtInt(stats.stars)],
      ["assertions", fmtInt(stats.source_assertions)],
      ["disposition conflicts", fmtInt(stats.conflicts.disposition)],
    ]);
  });

  it("has a clock that goes", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"], now: new Date("2026-12-23T20:17:58Z") });
    await act(async () => root.render(app("/search")));
    const clock = () => host.querySelector(".topbar__clock .tele__v")!.textContent;
    expect(clock()).toBe("2026-12-23 20:17:58");
    await act(async () => vi.advanceTimersByTime(3_000));
    expect(clock()).toBe("2026-12-23 20:18:01");
  });
});

describe("the head of a page, once the answers are there", () => {
  it("has the planet's name as its one heading, and the ways back beside it", async () => {
    const planet = Object.values(targets.targets)[0];
    const { name } = planet.candidate;
    const address = `/target/${encodeURIComponent(name)}`;
    const list = famous.planets.map((p, i) => (i ? p : { ...p, id: name, name }));
    let arrive = (_: Response) => {};
    vi.stubGlobal("fetch", (url: string) => {
      if (url === "/api/planets/famous") return Promise.resolve(Response.json({ ...famous, planets: list }));
      return url === `/api${address}` ? new Promise<Response>((resolve) => (arrive = resolve)) : never();
    });
    const headings = () => [...host.querySelectorAll("main h1")].map((h1) => h1.textContent);
    const ways = () => [...host.querySelectorAll(".vhead a")].map((a) => a.getAttribute("href"));
    await act(async () => root.render(app(address)));
    expect([headings(), ways()]).toEqual([[""], ["/search"]]); // the name is on its way
    await act(async () => arrive(Response.json(planet)));
    expect([headings(), ways()]).toEqual([[name], ["/search", "/planets"]]);
  });

  it("says on the overview that it reads the snapshots, until it has or cannot", async () => {
    const waits = () => host.querySelector(".vhead .state--loading")?.textContent;
    await act(async () => root.render(app("/")));
    expect(waits()).toContain("Reading the latest snapshots");
    act(() => root.unmount());

    root = createRoot(host);
    api({ "/api/stories": () => Response.json({ detail: "no snapshot" }, { status: 503 }) });
    await act(async () => root.render(app("/")));
    expect(waits()).toBeUndefined();
    act(() => root.unmount());

    root = createRoot(host);
    api({ "/api/stories": () => Response.json(stories) });
    await act(async () => root.render(app("/")));
    expect(waits()).toBeUndefined();
    expect(host.querySelector(".vhead .story-dispatch")!.textContent).not.toBe("");
    expect(host.querySelector(".vhead")!.textContent).toContain("Figures as of");
  });
});

describe("an answer that the page has asked for ahead", () => {
  const URL = "/api/attribution";
  let fetched: number;
  beforeEach(() => {
    fetched = 0;
    vi.stubGlobal("fetch", async () => {
      fetched++;
      return Response.json("asked again");
    });
  });
  const ask = getAttribution as unknown as () => Promise<string>;

  it("is taken once", async () => {
    window.firstData = { [URL]: Promise.resolve(Response.json("ahead")) };
    expect(await ask()).toBe("ahead");
    expect(fetched).toBe(0);
    expect(await ask()).toBe("asked again");
  });

  it("counts as never sent when it was lost on the way", async () => {
    const lost = Promise.reject(new TypeError("Failed to fetch"));
    lost.catch(() => {});
    window.firstData = { [URL]: lost };
    expect(await ask()).toBe("asked again");
    expect(fetched).toBe(1);
  });

  it("tells an error as any other", async () => {
    window.firstData = {
      [URL]: Promise.resolve(Response.json({ detail: "not computed yet" }, { status: 503 })),
    };
    await expect(ask()).rejects.toThrow("503 not computed yet for /attribution");
    expect(fetched).toBe(0);
  });

  it("is of no use any more once one of them was an error", async () => {
    // Roman's list is asked for after its numbers, so a Retry of those came upon the error of before
    window.firstData = {
      "/api/roman": Promise.resolve(new Response("down", { status: 502 })),
      [URL]: Promise.resolve(new Response("down", { status: 502 })),
    };
    await expect(getRoman()).rejects.toThrow("502");
    expect(await ask()).toBe("asked again");
  });

  it("is too old after a minute", async () => {
    window.firstData = { [URL]: Promise.resolve(Response.json("ahead")) };
    vi.spyOn(performance, "now").mockReturnValue(60_001);
    expect(await ask()).toBe("asked again");
  });

  it.each([
    ["does not come", () => never()],
    ["does not end", async () => ({ ok: true, json: () => never() }) as unknown as Response],
  ])("is not waited for longer than one of the page's own when it %s", async (_how, sent) => {
    vi.useFakeTimers();
    window.firstData = { [URL]: sent() };
    const asked = ask().catch((e: Error) => e.message);
    await vi.advanceTimersByTimeAsync(REQUEST_TIMEOUT_MS);
    expect(await asked).toBe("No answer from the API within 30s for /attribution");
  });
});

describe("when the app takes the place of the drawing", () => {
  const field = () => host.querySelector<HTMLInputElement>('input[type="search"]')!;
  const start = (address: string) => {
    host.innerHTML = page(address).html;
    host.dataset.drawn = "page";
  };
  const over = (address: string) =>
    act(async () => takeOver(host, () => root.render(app(address))));

  it("shows the same, and the view does not fade in once more", async () => {
    start("/search");
    const before = looks(host);
    await over("/search");
    const view = host.querySelector<HTMLElement>(".fadein")!;
    expect(view.style.animation).toBe("none");
    view.removeAttribute("style");
    expect(looks(host)).toBe(before);
    expect(host.dataset.drawn).toBeUndefined();
  });

  it("keeps what has been typed, and the search follows it", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    const asked: string[] = [];
    vi.stubGlobal("fetch", (url: string) => {
      asked.push(url);
      return never();
    });
    start("/search");
    field().focus();
    field().value = "trapp";
    field().setSelectionRange(2, 4);
    await over("/search");
    expect(field().value).toBe("trapp");
    expect(document.activeElement).toBe(field());
    expect([field().selectionStart, field().selectionEnd]).toEqual([2, 4]);
    await act(() => vi.advanceTimersByTimeAsync(1_000));
    expect(asked.filter((url) => url.includes("q=trapp"))).toHaveLength(1);
  });

  it("keeps the keyboard's place", async () => {
    start("/conflicts");
    host.querySelector<HTMLAnchorElement>('.rail a[href="/papers"]')!.focus();
    await over("/conflicts");
    expect(document.activeElement).toBe(host.querySelector('.rail a[href="/papers"]'));
  });

  it("keeps a strip where it was moved to", async () => {
    // jsdom lays nothing out, but remembers the number
    start("/conflicts");
    host.querySelector(".rail")!.scrollLeft = 480;
    await over("/conflicts");
    expect(host.querySelector(".rail")!.scrollLeft).toBe(480);
  });

  it("does what the last button would have done that was pressed", async () => {
    start("/conflicts");
    const tabs = () => [...host.querySelectorAll<HTMLButtonElement>(".tab")];
    const [, radius, period] = tabs();
    window.firstPress = period;
    window.firstPress = radius;
    await over("/conflicts");
    expect(tabs().map((tab) => tab.className)).toEqual(["tab", "tab is-active", "tab", "tab"]);
    expect(host.onclick).toBeNull();
  });

  it("keeps a tick and what was folded out", async () => {
    const asked: string[] = [];
    vi.stubGlobal("fetch", (url: string) => {
      asked.push(url);
      return never();
    });
    start("/conflicts");
    const tick = () => host.querySelector<HTMLInputElement>('input[type="checkbox"]')!;
    const more = () => host.querySelector("details")!;
    tick().checked = true;
    more().open = true;
    await over("/conflicts");
    expect([tick().checked, more().open]).toEqual([true, true]);
    expect(asked.some((url) => url.includes("dramatic=true"))).toBe(true);
  });

  it("ticks nothing by itself", async () => {
    start("/conflicts");
    await over("/conflicts");
    expect(host.querySelector<HTMLInputElement>('input[type="checkbox"]')!.checked).toBe(false);
    expect(host.querySelector("details")!.open).toBe(false);
  });

  it("does not follow a link again that the browser follows itself", async () => {
    start("/conflicts");
    window.firstPress = host.querySelector('.rail a[href="/papers"]');
    await over("/conflicts");
    expect(host.querySelector("h1")!.textContent).toBe("Conflicts");
  });

  it("does nothing where the app shows something else", async () => {
    host.innerHTML = '<div><input type="search"><button>More</button></div>';
    const field = host.querySelector("input")!;
    field.value = "typed";
    field.focus();
    window.firstPress = host.querySelector("button");
    const followed = vi.fn();
    const view = <div><p>no field</p><a onClick={followed}>another page</a></div>;
    await act(async () => takeOver(host, () => root.render(view)));
    expect(host.innerHTML).toBe("<div><p>no field</p><a>another page</a></div>");
    expect(document.activeElement).toBe(document.body);
    expect(followed).not.toHaveBeenCalled();
  });

  it("takes the focus from nobody who had none", async () => {
    start("/search");
    await over("/search");
    expect(document.activeElement).toBe(document.body);
    expect(field().value).toBe("");
  });

  it("works without a drawing as well", async () => {
    await over("/search");
    expect(host.querySelector("h1")!.textContent).toBe("Search");
  });
});
