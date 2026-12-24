/** Reveal a control the keyboard focuses inside a horizontal scroller (a tab strip, the phone
    nav rail): the browser does not scroll a partly visible element into view on sequential
    focus, so the ring could land under the strip's edge fade. scroll-margin on the controls
    (theme.css) keeps them clear of the fade. */
export function revealFocus(): () => void {
  const onFocus = (e: FocusEvent) => {
    const el = e.target;
    if (!(el instanceof HTMLElement) || !el.closest(".tabs, .rail")) return;
    el.scrollIntoView({ inline: "nearest", block: "nearest" });
  };
  document.addEventListener("focusin", onFocus);
  return () => document.removeEventListener("focusin", onFocus);
}

/** The same for the view or the tab that is open. On a phone the strips are wider than the screen,
    and a link can open one that stands past the edge. `fade` is the width of the fade over the
    strip's right end (theme.css). It goes into the page as text as well (firstPaint.tsx), so it uses
    nothing from outside. */
export function revealActive(strip: HTMLElement, fade: number): void {
  const active = strip.querySelector(".is-active");
  if (!active) return; // a planet's page is none of the rail's views
  const { left, right } = strip.getBoundingClientRect();
  const at = active.getBoundingClientRect();
  strip.scrollLeft += Math.min(0, at.left - left) + Math.max(0, at.right + fade - right);
}

/** The width of the fade over the end of the strip of views. */
export const STRIP_FADE = 40;

/** The view that is open, in the strip of views. */
export function revealView(): void {
  const rail = document.querySelector<HTMLElement>(".rail");
  if (rail) revealActive(rail, STRIP_FADE);
}
