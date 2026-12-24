import { useLayoutEffect, useRef, type RefObject } from "react";
import { revealActive } from "../lib/revealFocus";

/** The width of the fade over the end of a strip of tabs (theme.css). */
const FADE = 32;

/** For the strip of a list's tabs, which is wider than a phone: the open tab comes into sight, for the
    address can open one that stands past the edge, and stays there when `counts` make the tabs wider. */
export function useTabStrip(open: string | null, counts?: unknown): RefObject<HTMLDivElement> {
  const strip = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => revealActive(strip.current!, FADE), [open, counts]);
  return strip;
}
