import type { ReactNode } from "react";

/** A point and what there is to say about it. On a phone that waits behind the point: written out,
    the explanations were a screen of text before the list or the form they explain. Both are there,
    and the style sheet shows one (theme.css), for the build draws the page for any screen. */
export function Fold({ point, children }: { point: ReactNode; children: ReactNode }) {
  return (
    <>
      <span className="fold-out">
        {point} {children}
      </span>
      <details className="fold-in">
        <summary>{point}</summary>
        {children}
      </details>
    </>
  );
}
