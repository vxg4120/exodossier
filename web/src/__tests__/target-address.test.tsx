// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter, useLocation, useNavigate, type NavigateFunction } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import indexHtml from "../../index.html?raw";
import App from "../App";
import targets from "../api/fixtures/targets.json";
import type { TargetDetail } from "../api/types";
import { SITE_ORIGIN } from "../seo";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const dossiers = (targets as unknown as { targets: Record<string, TargetDetail> }).targets;
const [b, c] = [dossiers["10589"], dossiers["10590"]]; // TRAPPIST-1 b and c
/** What the API was asked for, and the answers it still owes. */
let asked: string[] = [];
let answers: ((t: TargetDetail) => void)[] = [];
let refusals: ((e: Error) => void)[] = [];

vi.mock("../api/client", async (original) => ({
  ...(await original<object>()),
  getStats: () => new Promise(() => {}),
  getFamousPlanets: () => new Promise(() => {}),
  getConflicts: () => new Promise(() => {}),
  getTarget: (id: string) => {
    asked.push(id);
    return new Promise((resolve, reject) => {
      answers.push(resolve as (t: TargetDetail) => void);
      refusals.push(reject);
    });
  },
}));
vi.mock("../lib/tour", () => ({ endTour: () => {}, maybeAutoStartTour: () => {}, startTour: () => {} }));

let host: HTMLDivElement;
let root: Root;
let go: NavigateFunction;
let address: string;
function Bar() {
  go = useNavigate();
  const { pathname, search, hash } = useLocation();
  address = pathname + search + hash;
  return null;
}
const mount = async (entries: string[]) => {
  await act(async () =>
    root.render(
      <MemoryRouter initialEntries={entries}>
        <Bar />
        <App />
      </MemoryRouter>,
    ),
  );
  await act(async () => void (await vi.dynamicImportSettled()));
};
const answer = (t: TargetDetail) => act(async () => answers.shift()!(t));
const navigate = async (to: string | number) => {
  await act(async () => (typeof to === "number" ? go(to) : go(to)));
  await act(async () => void (await vi.dynamicImportSettled()));
};
/** The planet's name, once the page has it: until then there is a gap of its height. */
const heading = () => host.querySelector(".idhead__name:not([data-arriving])")?.textContent;

beforeEach(() => {
  asked = [];
  answers = [];
  refusals = [];
  document.head.innerHTML = /<head>(.*)<\/head>/s.exec(indexHtml)?.[1] ?? "";
  window.scrollTo = vi.fn() as unknown as typeof window.scrollTo;
  Element.prototype.getClientRects = function () {
    return (this.isConnected ? [{}] : []) as unknown as DOMRectList;
  };
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

/** The number of a planet changes with every nightly rebuild, so an address that is copied or
    bookmarked has to be the planet's own. */
describe("the address of a dossier", () => {
  it.each([
    ["/target/4728", "4728"],
    ["/target/TIC%20278892590", "TIC 278892590"],
    ["/target/trappist-1b?from=mail#claims", "trappist-1b"],
  ])("becomes the planet's own on %s, with one request and no new history entry", async (at, id) => {
    await mount(["/conflicts", at]);
    expect(address).toBe(at);
    await answer(b);
    expect(heading()).toBe("TRAPPIST-1 b");
    expect(address).toBe(`/target/TRAPPIST-1%20b${/[?#].*/.exec(at)?.[0] ?? ""}`);
    expect(asked).toEqual([id]);
    await navigate(-1);
    expect(address).toBe("/conflicts");
    await navigate(1);
    expect(address).toMatch(/^\/target\/TRAPPIST-1%20b/);
    expect(asked).toEqual([id, "TRAPPIST-1 b"]);
  });

  it("stays when it is the planet's own already, or when an older API does not say", async () => {
    await mount(["/target/TRAPPIST-1%20b"]);
    await answer(b);
    expect(address).toBe("/target/TRAPPIST-1%20b");
    await navigate("/target/4728");
    await answer({ ...b, candidate: { ...b.candidate, preferred_id: undefined } });
    expect([address, heading()]).toEqual(["/target/4728", "TRAPPIST-1 b"]);
    await navigate("/target/4729");
    await answer({ ...c, candidate: { ...c.candidate, preferred_id: null } });
    expect([address, heading()]).toEqual(["/target/4729", "TRAPPIST-1 c"]);
  });

  // the old dossier stands for one render under the new address, and must not rename it
  it("follows the visitor to the next planet, and back", async () => {
    await mount(["/target/4728"]);
    await answer(b);
    await navigate("/target/4729");
    expect(address).toBe("/target/4729");
    expect(heading()).toBeUndefined();
    await answer(c);
    expect([address, heading()]).toEqual(["/target/TRAPPIST-1%20c", "TRAPPIST-1 c"]);
    await navigate(-1);
    await answer(b);
    expect([address, heading()]).toEqual(["/target/TRAPPIST-1%20b", "TRAPPIST-1 b"]);
    expect(asked).toEqual(["4728", "4729", "TRAPPIST-1 b"]);
  });

  it("moves neither the window nor the focus when it changes", async () => {
    await mount(["/conflicts"]);
    const link = host.querySelector<HTMLElement>(".colophon a[href='/about']")!;
    link.focus();
    await navigate("/target/4728"); // the focus goes to the heading once there is one
    const scrolled = vi.mocked(window.scrollTo).mock.calls.length;
    await answer(b);
    expect(address).toBe("/target/TRAPPIST-1%20b");
    expect(vi.mocked(window.scrollTo).mock.calls.length).toBe(scrolled);
    await act(async () => void (await vi.waitFor(() => expect(document.activeElement!.tagName).toBe("H1"))));
    const field = document.createElement("input");
    host.querySelector("main")!.append(field);
    field.focus();
    await act(async () => void (await new Promise((r) => setTimeout(r, 100))));
    expect(document.activeElement).toBe(field);
  });
});

/** The tab's title and the canonical link are the planet's under either address. */
describe("the head of a dossier whose address changed", () => {
  const canonical = () => document.head.querySelector('link[rel="canonical"]')?.getAttribute("href");

  it("names the planet when the visitor came from another page", async () => {
    await mount(["/conflicts"]);
    await navigate("/target/4728");
    await answer(b);
    expect(document.title).toBe("TRAPPIST-1 b · ExoDossier");
    expect(canonical()).toBe(`${SITE_ORIGIN}/target/TRAPPIST-1%20b`);
  });

  it("stays the one that the server wrote for the page", async () => {
    const marker = document.createElement("meta");
    marker.setAttribute("name", "exo:head-path");
    marker.setAttribute("content", "/target/4728");
    document.head.append(marker);
    document.title = "TRAPPIST-1 b: what NASA and ExoFOP each say · ExoDossier";
    document.head.querySelector('link[rel="canonical"]')!.setAttribute("href", "the server's");
    await mount(["/target/4728"]);
    await answer(b);
    expect(address).toBe("/target/TRAPPIST-1%20b");
    expect(document.title).toBe("TRAPPIST-1 b: what NASA and ExoFOP each say · ExoDossier");
    expect(canonical()).toBe("the server's");
    // and is gone from the next one
    await navigate("/target/4729");
    await answer(c);
    expect(document.title).toBe("TRAPPIST-1 c · ExoDossier");
    expect(canonical()).toBe(`${SITE_ORIGIN}/target/TRAPPIST-1%20c`);
  });
});

describe("an address that names nothing", () => {
  const says = () => host.querySelector("main")!.textContent;

  it("is a page of its own, and the search takes the name along", async () => {
    await mount(["/target/Keplar-452%20b"]);
    await act(async () =>
      refusals[0](new Error("404 No target resolves for 'Keplar-452 b' for /target/Keplar-452%20b")),
    );
    expect(host.querySelector("main h1")?.textContent).toBe("Page not found");
    expect(says()).toContain("No star or planet in the catalog goes by Keplar-452 b.");
    expect(says()).not.toMatch(/Signal lost|Retry/);
    expect(document.title).toBe("Page not found · ExoDossier");
    const links = [...host.querySelectorAll("main .btn")].map((a) => a.getAttribute("href"));
    expect(links).toEqual(["/", "/search?q=Keplar-452%20b"]);
    // and the next planet has its own title again
    await navigate("/target/4728");
    await act(async () => answers[1](b));
    expect([heading(), document.title]).toEqual(["TRAPPIST-1 b", "TRAPPIST-1 b · ExoDossier"]);
  });

  it("is not what an API that fails is taken for", async () => {
    await mount(["/target/Kepler-452%20b"]);
    expect(host.querySelectorAll("[data-arriving]")).toHaveLength(1);
    await act(async () => refusals[0](new Error("500 Internal Server Error for /target/x")));
    expect(says()).toMatch(/Signal lost.*Retry/);
    // nor does the page go on as if the name were still to come
    expect(host.querySelectorAll("[data-arriving]")).toHaveLength(0);
  });
});

it("does not show the number of the row, which changes every night", async () => {
  await mount(["/target/4728"]);
  await answer(b);
  expect(host.querySelector("main")!.textContent).not.toContain("candidate #");
  expect(host.querySelector("main")!.textContent).not.toContain(String(b.candidate.candidate_id));
});
