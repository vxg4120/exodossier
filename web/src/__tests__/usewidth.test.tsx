// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useWidth } from "../hooks/useWidth";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

function Plot({ empty = false }: { empty?: boolean }) {
  const [ref, width] = useWidth<HTMLDivElement>(320);
  return empty ? null : <div ref={ref}>{width}</div>;
}

/** What the browser says of the element: 500 px wide at first, then whatever `resize` tells it. */
function stubSize() {
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(500);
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
  return { watching, resize: (w: number) => act(() => watching.forEach((tell) => tell(w))) };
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
});
