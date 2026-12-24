import type { ReactNode } from "react";
import { useMedia } from "../hooks/useMedia";

/** A point and what there is to say about it. On a phone that waits behind the point: written out,
    the explanations were a screen of text before the list or the form they explain. */
export function Fold({ point, children }: { point: ReactNode; children: ReactNode }) {
  const phone = useMedia("(max-width: 560px)");
  return phone ? (
    <details>
      <summary>{point}</summary>
      {children}
    </details>
  ) : (
    <>
      {point} {children}
    </>
  );
}
