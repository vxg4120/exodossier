// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter, useLocation, useNavigate, useNavigationType, type Location, type NavigateFunction } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { readList, useListParams, writeList } from "../hooks/useListParams";
import { useSearchBox } from "../hooks/useSearchBox";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const LIST = { limit: 40, filters: { tab: ["disposition", "radius", "teff"] } } as const;
const read = (search: string) => readList(new URLSearchParams(search), LIST);
const plain = read("");

/** The address is the list: every value it gives is one the list knows, and nothing that is
    already the default is spelled out. */
describe("readList and writeList", () => {
  it("reads the page, the tab and the search", () => {
    expect(read("?tab=teff&q=kepler&page=3")).toEqual({ page: 3, q: "kepler", filters: { tab: "teff" } });
  });

  it("falls back to the default for anything it does not know", () => {
    expect(plain).toEqual({ page: 1, q: "", filters: { tab: "disposition" } });
    for (const page of ["0", "-1", "abc", "1.5", ""]) expect(read(`?page=${page}`).page).toBe(1);
    for (const tab of ["nonsense", "RADIUS", ""]) expect(read(`?tab=${tab}`)).toEqual(plain);
  });

  // the API answers 422 to an offset above a million
  it("stops at the last page the API accepts", () => {
    const { page } = read("?page=99999999999");
    expect((page - 1) * LIST.limit).toBe(1_000_000);
  });

  it("writes nothing for the defaults, and reads back what it wrote", () => {
    expect(writeList(plain, LIST).toString()).toBe("");
    const list = { page: 2, q: "a b", filters: { tab: "radius" } } as const;
    const search = writeList(list, LIST).toString();
    expect(search).toBe("tab=radius&q=a+b&page=2");
    expect(read(search)).toEqual(list);
  });

  it("leaves the rest of the address alone", () => {
    const base = new URLSearchParams("lang=en&tab=teff&page=7");
    expect(writeList({ ...plain, q: "x" }, LIST, base).toString()).toBe("lang=en&q=x");
  });
});

let list: ReturnType<typeof useListParams<typeof LIST>>;
let draft: string;
let type: (text: string) => void;
let at: Location;
let how: string;
let go: NavigateFunction;
function Probe() {
  list = useListParams(LIST);
  [draft, type] = useSearchBox(list.q, list.search);
  at = useLocation();
  how = useNavigationType();
  go = useNavigate();
  return null;
}

let root: Root;
const open = (...entries: string[]) =>
  act(async () => root.render(<MemoryRouter initialEntries={entries}><Probe /></MemoryRouter>));
const change = (fn: () => void) => act(async () => fn());
const address = () => at.pathname + at.search;

beforeEach(() => {
  vi.useFakeTimers();
  root = createRoot(document.createElement("div"));
});
afterEach(async () => {
  await act(async () => root.unmount());
  vi.useRealTimers();
});

describe("useListParams", () => {
  it("turns a page with a history entry, so Back returns to the page before", async () => {
    await open("/conflicts");
    await change(() => list.setOffset(40));
    expect([address(), how, list.offset]).toEqual(["/conflicts?page=2", "PUSH", 40]);
    await change(() => go(-1));
    expect([address(), list.offset]).toEqual(["/conflicts", 0]);
  });

  // the new tab is never asked for the page of the old one
  it("opens a new tab on its first page, in the same step", async () => {
    await open("/conflicts?page=4");
    await change(() => list.openTab({ tab: "radius" }));
    expect([address(), how, list.offset]).toEqual(["/conflicts?tab=radius", "PUSH", 0]);
  });

  it("opens a tab again on the page it was left on, also after Back", async () => {
    await open("/conflicts?page=4");
    await change(() => list.openTab({ tab: "radius" }));
    await change(() => list.setOffset(40));
    await change(() => go("/target/601"));
    await change(() => go(-1));
    await change(() => list.openTab({ tab: "disposition" }));
    expect(address()).toBe("/conflicts?page=4");
    await change(() => list.openTab({ tab: "radius" }));
    expect(address()).toBe("/conflicts?tab=radius&page=2");
  });

  it("takes no history entry for choosing what is chosen already", async () => {
    await open("/conflicts?tab=disposition&page=2");
    const { key } = at;
    await change(() => list.openTab({ tab: "disposition" }));
    await change(() => list.setOffset(40));
    expect(at.key).toBe(key);
  });

  // a debounced search fires after a tab was opened: it must not bring the old tab back
  it("builds a change on the address of the moment, not of the render it was made in", async () => {
    await open("/conflicts?tab=radius");
    const stale = list;
    await change(() => {
      list.openTab({ tab: "teff" });
      stale.search("kepler");
    });
    expect(address()).toBe("/conflicts?tab=teff&q=kepler");
  });
});

describe("useSearchBox", () => {
  const pause = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));

  it("commits what was typed after a pause, over the same history entry", async () => {
    await open("/", "/search");
    await change(() => go("/search"));
    await change(() => type("t"));
    await pause(200);
    await change(() => type("tr"));
    await pause(200);
    expect(address()).toBe("/search");
    await pause(60);
    expect([address(), how]).toEqual(["/search?q=tr", "REPLACE"]);
    await change(() => go(-1));
    expect(address()).toBe("/search");
  });

  it("follows the address when it changes from outside, and drops the commit that was waiting", async () => {
    await open("/search?q=trappist");
    expect(draft).toBe("trappist");
    await change(() => type("trapp"));
    await change(() => go("/search")); // the Search link in the rail
    expect(draft).toBe("");
    await pause(300);
    expect(address()).toBe("/search");
    await change(() => go(-1));
    expect(draft).toBe("trappist");
  });

  it("keeps the letters typed while its own commit is on the way", async () => {
    await open("/search");
    await change(() => type("tr"));
    await change(() => {
      vi.advanceTimersByTime(250);
      type("tra");
    });
    expect([address(), draft]).toEqual(["/search?q=tr", "tra"]);
    await pause(300);
    expect(address()).toBe("/search?q=tra");
  });
});
