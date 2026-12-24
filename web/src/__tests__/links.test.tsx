// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";
import App from "../App";
import { PAGES } from "../pages";
import theme from "../theme.css?raw";

vi.hoisted(() => vi.stubEnv("VITE_API_MOCK", "1"));
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

/** Each page, and what it has for a filter that finds nothing. */
const ADDRESSES = [
  ...Object.keys(PAGES).map((path) => path.replace(":id", "55%20Cnc%20e").replace("*", "/nothing/here")),
  "/search?q=zzz",
  "/conflicts?tab=radius&q=zzz",
  "/papers?tab=new",
  "/target/Kepler-1517%20b",
];

/** Where the style sheet underlines a link that nobody points at. */
const UNDERLINED = [...theme.replace(/\/\*.*?\*\//gs, "").matchAll(/([^{}]+)\{[^{}]*text-decoration: underline/g)]
  .map(([, selector]) => selector.trim())
  .filter((selector) => selector !== "a:hover")
  .join();

/** Color alone tells many readers nothing. */
it("underlines every link that stands among other words", async () => {
  window.scrollTo = () => {};
  localStorage.setItem("exo_tour_done", "1");
  for (const { View } of Object.values(PAGES)) await View.load();
  const words = (n: Node) => /[\p{L}\d]{2}/u.test(n.textContent!);
  let links = 0;
  const plain: string[] = [];
  for (const at of ADDRESSES) {
    const host = document.body.appendChild(document.createElement("div"));
    const root = createRoot(host);
    await act(async () => root.render(<MemoryRouter initialEntries={[at]}><App /></MemoryRouter>));
    while (host.querySelector(".state--loading")) await act(() => new Promise<void>((later) => setTimeout(later, 20)));
    for (const link of host.querySelectorAll(".view a")) {
      const around = link.parentElement!;
      const beside = [...around.childNodes].filter((n) => n !== link && words(n));
      // a link with a class of its own is mostly the name of a row, and what follows says more of it
      if (!(link.className ? beside.filter((n) => n instanceof Text) : beside).length) continue;
      links++;
      if (!link.matches(UNDERLINED)) plain.push(`${at}: ${around.outerHTML}`);
    }
    await act(async () => root.unmount());
    host.remove();
  }
  expect(plain).toEqual([]);
  expect(links).toBeGreaterThan(20);
}, 60_000);
