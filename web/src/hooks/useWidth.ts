import { useCallback, useRef, useState } from "react";
import { flushSync } from "react-dom";

/** What a panel has on a sheet of A4 or Letter, in CSS pixels. */
const PAPER_W = 660;

/** Width of the element, tracked with a ResizeObserver; `fallback` until the first measure. The
    story charts and the congestion heatmap draw at their container's measured pixel width rather
    than scaling a viewBox, so type stays at its token size on a phone instead of shrinking with
    the plot.

    The element is measured by the ref itself, which React calls when it is in the page and before
    the browser paints: also when it only appears later, and never when a page is rendered to a
    string, where there is nothing to measure.

    Paper is narrower than most windows, and a drawing shrinks to fit on it with all its words
    (theme.css). So a wide one is drawn again before the page is printed, for the room of a panel, or
    for `paper` where that is shared. */
export function useWidth<T extends HTMLElement>(fallback: number, paper = PAPER_W) {
  const [width, setWidth] = useState(fallback);
  const release = useRef(() => {});
  const ref = useCallback(
    (el: T | null) => {
      release.current();
      release.current = () => {};
      if (!el) return;
      const measure = () => setWidth(el.clientWidth || fallback);
      measure();
      // at once: the browser lays the page out for the printer right after the event
      const toPaper = () => flushSync(() => setWidth((w) => Math.min(w, paper)));
      window.addEventListener("beforeprint", toPaper);
      window.addEventListener("afterprint", measure);
      // Firefox says `afterprint` while the page is still laid out for the paper. (Safari 13 cannot tell.)
      const print = window.matchMedia?.("print");
      const toScreen = (e: MediaQueryListEvent) => void (e.matches || measure());
      print?.addEventListener?.("change", toScreen);
      const observer =
        typeof ResizeObserver === "undefined"
          ? null
          : new ResizeObserver(([entry]) => {
              const w = Math.floor(entry.contentRect.width);
              if (w > 0) setWidth(w);
            });
      observer?.observe(el);
      release.current = () => {
        observer?.disconnect();
        window.removeEventListener("beforeprint", toPaper);
        window.removeEventListener("afterprint", measure);
        print?.removeEventListener?.("change", toScreen);
      };
    },
    [fallback, paper],
  );
  return [ref, width] as const;
}
