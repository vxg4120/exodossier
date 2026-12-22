import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { DispositionBadge } from "../components/DispositionBadge";
import { dispositionMeta } from "../lib/dispositions";
import targets from "../api/fixtures/targets.json";

/** NASA lists 59 planets that papers have questioned. "Ambiguous" is the TESS working group's word
    for something else, so the mark has a word of its own, and the badge says what it means. */
describe("a controversial planet", () => {
  it("has a badge of its own that explains the word", () => {
    const badge = renderToStaticMarkup(<DispositionBadge disposition="CONTROVERSIAL" />);
    expect(badge).toContain("Controversial");
    expect(badge).toContain('title="NASA lists it as a planet and marks that papers have questioned it"');
  });

  it("leaves the badges that need no explanation without one", () => {
    expect(renderToStaticMarkup(<DispositionBadge disposition="CONFIRMED" />)).not.toContain("title");
  });
});

describe("dispositionMeta", () => {
  it("has a word for every verdict in the offline catalog", () => {
    const verdicts = new Set(
      Object.values(targets.targets).flatMap((t) =>
        t.attributes.flatMap((a) => a.assertions.map((x) => x.canonical_disposition)),
      ),
    );
    verdicts.delete(null);
    expect(verdicts).toContain("CONTROVERSIAL");
    for (const v of verdicts) expect(dispositionMeta(v).className).not.toBe("disp-unknown");
  });
});
