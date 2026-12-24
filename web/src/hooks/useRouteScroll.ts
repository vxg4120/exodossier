import { useLayoutEffect } from "react";
import { useLocation, useNavigationType, type Location, type NavigationType } from "react-router-dom";
import { REQUEST_TIMEOUT_MS } from "../api/client";
import { readSession, writeSession } from "../lib/session";

/* Where a page opens, and where Back puts the reader. App calls useRouteScroll() once; a view
   never scrolls or focuses on a route change itself.

   Without this a link followed from far down one page opened the next one at the old position, cut
   to its height, and Back landed wherever the browser could get to before the data had arrived.
   React Router's own ScrollRestoration needs a data router, and the app runs on BrowserRouter.

   - A link to another page opens it at the top. Every planet has its own page.
   - A change of the query alone (a tab, a page of a list, a search) moves nothing.
   - Back, Forward and a reload return to the place that was left, as soon as the page is tall
     enough to hold it. After about two seconds, or once the reader scrolls, it is let go.

   After a link to another page the focus goes to the new page's heading, unless what had it is
   still at hand (a rail link). */

export type ScrollRule = "top" | "stay" | "return";

const bare = (path: string) => path.split("/").filter(Boolean).join("/");

/** What a route change does to the window, by the kind of navigation and the two paths. */
export function scrollRule(action: `${NavigationType}`, from: string, to: string): ScrollRule {
  if (action === "POP") return "return";
  return bare(from) === bare(to) ? "stay" : "top";
}

/** The state of a navigation that only writes the address of the open page another way, as
    useTarget does once it knows which planet a number stands for. The page goes on as it was. */
export const SAME_PAGE = { samePage: true };

const STORE = "exo_scroll";
const PATIENCE_MS = 2000;
/** A page can come back a little shorter than it was left (a row less, a line that wraps
    differently), and its last lines still count as reached. */
const SLACK_PX = 100;

/* The window has one scroll position, so its memory is the module's. */

/** Where the reader left each history entry. An entry is in here only once it was left, so
    finding one means that the reader is coming back to it. */
const left = new Map<string, number>();
let here: { id: string; path: string } | null = null;
/** The last position the reader saw. It comes from the scroll event, because once the new page has
    rendered, window.scrollY is already cut to its height. */
let lastY = 0;
/** The place a return is still working towards. Leaving again before it is reached keeps it. */
let target: number | null = null;
let stopReturn = () => {};
let stopFocus = () => {};

/** The reader has begun before the app was there (lib/takeOver.ts), and stays where they are. */
export const letGo = (): void => stopReturn();

/** The first entry of every document has the key "default", so its path tells it apart. */
function entryId(l: Location): string {
  return l.key === "default" ? `default:${l.pathname}` : l.key;
}

/** Take back the places kept through a reload, or through a visit to another site. */
function recall(id: string): void {
  const kept = readSession(STORE);
  if (kept && typeof kept === "object") {
    for (const [entry, y] of Object.entries(kept)) if (typeof y === "number") left.set(entry, y);
  }
  // a fresh visit to an address seen earlier in this tab starts at its top
  const [load] = performance.getEntriesByType?.("navigation") ?? [];
  const type = (load as PerformanceNavigationTiming | undefined)?.type;
  if (type !== "reload" && type !== "back_forward") left.delete(id);
}

function keep(): void {
  if (here) writeSession(STORE, { ...Object.fromEntries(left), [here.id]: target ?? lastY });
}

/** Run `step` now and once a frame until it returns true, the time is up, or the returned function
    stops it; then `end`. The step runs before the clock is read, so a tab that was in the
    background gets its try when it is looked at again. */
function untilDone(patienceMs: number, step: () => boolean, end: () => void = () => {}): () => void {
  const deadline = performance.now() + patienceMs;
  let frame = 0;
  let over = false;
  const stop = () => {
    if (over) return;
    over = true;
    cancelAnimationFrame(frame);
    end();
  };
  const run = () => {
    if (step() || performance.now() >= deadline) stop();
    else frame = requestAnimationFrame(run);
  };
  run();
  return stop;
}

const SCROLL_KEYS = ["ArrowUp", "ArrowDown", "PageUp", "PageDown", "Home", "End", " ", "Tab"];

function readerScrolls(e: Event): boolean {
  // a trackpad's swipe back goes on sending sideways wheel events to the page it opens
  if (e instanceof WheelEvent) return Math.abs(e.deltaY) > Math.abs(e.deltaX);
  if (e instanceof KeyboardEvent) return SCROLL_KEYS.includes(e.key);
  return true;
}

function returnTo(place: number): void {
  let seen = { y: 0, height: -1 };
  let reached = false;
  let stop = () => {};
  const onReader = (e: Event) => {
    if (readerScrolls(e)) stop();
  };
  const signs = ["wheel", "touchmove", "pointerdown", "keydown"];
  for (const s of signs) window.addEventListener(s, onReader, { capture: true, passive: true });
  target = place;
  stop = stopReturn = untilDone(
    PATIENCE_MS,
    () => {
      const height = document.documentElement.scrollHeight;
      // the window moved on a page that did not change: that was the reader (the scrollbar, a find)
      if (height === seen.height) return Math.abs(window.scrollY - seen.y) > 1;
      // The page changed. Tall enough, it goes to the place, again if it was there before: panels
      // above it that land late push it down. Too short, it waits at the top.
      if (height - window.innerHeight + SLACK_PX >= place) {
        window.scrollTo(0, place);
        reached = true;
      } else if (!reached) {
        window.scrollTo(0, 0);
      }
      seen = { y: window.scrollY, height };
      return false;
    },
    () => {
      for (const s of signs) window.removeEventListener(s, onReader, { capture: true });
      target = null;
    },
  );
}

/** Whether the keyboard has somewhere to go on from: not from the body, and not from an element
    that is not drawn (while the code of a view loads, the old view is hidden and still there). */
const holdsFocus = (el: Element | null): el is Element =>
  el !== null && el !== document.body && el.getClientRects().length > 0;

/** The link that was followed goes with its page, and the focus would fall to the body: a keyboard
    starts over from the top bar, and a screen reader says nothing. The new heading takes it. */
function focusHeading(): void {
  let holder = document.activeElement;
  // the rail and the top bar outlive every page
  if (holdsFocus(holder) && !holder.closest("main")) return;
  // so does the colophon, but its link is now at the far end of a page that opened at the top
  if (holder instanceof HTMLElement && holder.closest(".colophon")) holder.blur();
  const settled = performance.now() + PATIENCE_MS;
  let first = true;
  // a planet's heading comes with its data, so the wait for it is as long as a request may take
  stopFocus = untilDone(REQUEST_TIMEOUT_MS, () => {
    // a view that stays (the next planet of the same star) still shows its old heading before it
    // renders again
    if (first) {
      first = false;
      return false;
    }
    const now = document.activeElement;
    // Still where it was: that can go too, a moment after the address, so it is watched for a
    // while. Anywhere else is the choice of the view, or of the reader, and better.
    if (holdsFocus(now)) return now !== holder || performance.now() >= settled;
    const heading = document.querySelector<HTMLElement>("main h1:not([data-arriving])");
    if (heading) {
      heading.tabIndex = -1;
      heading.focus({ preventScroll: true });
      holder = heading;
    }
    return false;
  });
}

/** The address changed; the new view is in the document and not painted yet. */
function arrive(action: `${NavigationType}`, to: Location): void {
  const from = here;
  here = { id: entryId(to), path: to.pathname };
  const rule = from ? scrollRule(action, from.path, here.path) : "return";
  // The same page under a rewritten address (a search being typed, a planet's name in place of its
  // number): nothing moves, and a return or a wait for the heading that is under way goes on.
  if (action === "REPLACE" && (rule === "stay" || to.state?.samePage)) return;

  if (from) left.set(from.id, target ?? lastY);
  else recall(here.id);
  stopReturn();
  stopFocus();

  const place = rule === "return" ? left.get(here.id) : undefined;
  if (place !== undefined) returnTo(place);
  else if (from && rule !== "stay") window.scrollTo(0, 0);
  if (rule === "top") focusHeading();
  lastY = window.scrollY;
}

export function useRouteScroll(): void {
  const to = useLocation();
  const action = useNavigationType();

  useLayoutEffect(() => {
    const before = window.history.scrollRestoration;
    window.history.scrollRestoration = "manual";
    const onScroll = () => {
      lastY = window.scrollY;
    };
    // a phone drops a tab in the background without another word, so its places are kept then too
    const onHidden = () => {
      if (document.visibilityState === "hidden") keep();
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("pagehide", keep);
    document.addEventListener("visibilitychange", onHidden);
    return () => {
      window.history.scrollRestoration = before;
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("pagehide", keep);
      document.removeEventListener("visibilitychange", onHidden);
      stopReturn();
      stopFocus();
      left.clear();
      here = null;
    };
  }, []);

  // before the paint, so the new page is never drawn at the old position
  useLayoutEffect(() => arrive(action, to), [to]); // eslint-disable-line react-hooks/exhaustive-deps
}
