// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useWidth } from "../hooks/useWidth";

const env = globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean };
env.IS_REACT_ACT_ENVIRONMENT = true;

function Plot({ empty = false, paper }: { empty?: boolean; paper?: number }) {
  const [ref, width] = useWidth<HTMLDivElement>(320, paper);
  return empty ? null : <div ref={ref}>{width}</div>;
}

/** What the browser says of the element: 500 px wide at first, then whatever `resize` tells it. */
function stubSize() {
  const measured = vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(500);
  const watching = new Set<(w: number) => void>();
  vi.stubGlobal(
    "ResizeObserver",
    class {
      private readonly tell: (w: number) => void;
      constructor(callback: (entries: { contentRect: { width: number } }[]) => void) {
        this.tell = (width) => callback([{ contentRect: { width } }]);
      }
      observe = () => watching.add(this.tell);
      disconnect = () => watching.delete(this.tell);
    },
  );
  return { watching, measured, resize: (w: number) => act(() => watching.forEach((tell) => tell(w))) };
}

/** As a browser does it, without React's help for tests: it lays the page out right after the event,
    and what React would do later comes too late. */
function print() {
  env.IS_REACT_ACT_ENVIRONMENT = false;
  window.dispatchEvent(new Event("beforeprint"));
  env.IS_REACT_ACT_ENVIRONMENT = true;
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("useWidth", () => {
  it("has nothing to warn of when a page is rendered to a string", () => {
    const warned = vi.spyOn(console, "error").mockImplementation(() => {});
    expect(renderToStaticMarkup(<Plot />)).toBe("<div>320</div>");
    expect(warned).not.toHaveBeenCalled();
  });

  it("measures the element, follows it, and lets go of it", () => {
    const { watching, resize } = stubSize();
    const box = document.createElement("div");
    const root = createRoot(box);
    act(() => root.render(<Plot />));
    expect(box.textContent).toBe("500");
    resize(260.7);
    expect(box.textContent).toBe("260");
    resize(0); // hidden: the last width it had is a better guess than none
    expect(box.textContent).toBe("260");
    act(() => root.unmount());
    expect(watching.size).toBe(0);
  });

  it("draws a wide one again for the paper, and as it was afterwards", () => {
    const { resize } = stubSize();
    const box = document.createElement("div");
    const root = createRoot(box);
    act(() => root.render(<Plot />));
    print();
    expect(box.textContent).toBe("500"); // that fits
    resize(1400);
    print();
    expect(box.textContent).toBe("660");
    act(() => void window.dispatchEvent(new Event("afterprint")));
    expect(box.textContent).toBe("500"); // what the element measures now
    act(() => root.render(<Plot paper={320} />)); // one of two side by side
    print();
    expect(box.textContent).toBe("320");
    act(() => root.unmount());
    const failed = vi.spyOn(console, "error").mockImplementation(() => {});
    print();
    expect(failed).not.toHaveBeenCalled();
  });

  it("has its width back once the paper's rules are gone, which Firefox tells later than the end of the print", () => {
    const rules = new Set<(e: { matches: boolean }) => void>();
    const media = {
      addEventListener: (_: string, tell: (e: { matches: boolean }) => void) => rules.add(tell),
      removeEventListener: (_: string, tell: (e: { matches: boolean }) => void) => rules.delete(tell),
    };
    vi.stubGlobal("matchMedia", (what: string) => what === "print" && media);
    const paper = (matches: boolean) => act(() => rules.forEach((tell) => tell({ matches })));
    const { measured } = stubSize();
    const box = document.createElement("div");
    const root = createRoot(box);
    act(() => root.render(<Plot paper={320} />));
    print();
    measured.mockReturnValue(1_250); // as it stands on the sheet
    paper(true);
    expect(box.textContent).toBe("320");
    act(() => void window.dispatchEvent(new Event("afterprint")));
    measured.mockReturnValue(500);
    paper(false);
    expect(box.textContent).toBe("500");
    act(() => root.unmount());
    expect(rules.size).toBe(0);
  });

  it("measures an element that only appears once there is something to draw", () => {
    const { watching } = stubSize();
    const box = document.createElement("div");
    const root = createRoot(box);
    act(() => root.render(<Plot empty />));
    act(() => root.render(<Plot />));
    expect(box.textContent).toBe("500");
    act(() => root.unmount());
    expect(watching.size).toBe(0);
  });

  it("goes without that in Safari 13, which cannot tell", () => {
    vi.stubGlobal("matchMedia", () => ({ matches: false }));
    stubSize();
    const box = document.createElement("div");
    const root = createRoot(box);
    act(() => root.render(<Plot />));
    expect(box.textContent).toBe("500");
    act(() => root.unmount());
    expect(box.textContent).toBe("");
  });
});
