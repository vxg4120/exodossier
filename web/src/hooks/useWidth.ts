import { useCallback, useRef, useState } from "react";

/** Width of the element, tracked with a ResizeObserver; `fallback` until the first measure. The
    story charts and the congestion heatmap draw at their container's measured pixel width rather
    than scaling a viewBox, so type stays at its token size on a phone instead of shrinking with
    the plot.

    The element is measured by the ref itself, which React calls when it is in the page and before
    the browser paints: also when it only appears later, and never when a page is rendered to a
    string, where there is nothing to measure. */
export function useWidth<T extends HTMLElement>(fallback: number) {
  const [width, setWidth] = useState(fallback);
  const observer = useRef<ResizeObserver | null>(null);
  const ref = useCallback(
    (el: T | null) => {
      observer.current?.disconnect();
      observer.current = null;
      if (!el) return;
      setWidth(el.clientWidth || fallback);
      if (typeof ResizeObserver === "undefined") return;
      observer.current = new ResizeObserver(([entry]) => {
        const w = Math.floor(entry.contentRect.width);
        if (w > 0) setWidth(w);
      });
      observer.current.observe(el);
    },
    [fallback],
  );
  return [ref, width] as const;
}
