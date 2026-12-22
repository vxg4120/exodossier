// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import roman from "../api/fixtures/roman.json";
import targets from "../api/fixtures/targets.json";
import * as client from "../api/client";
import type { RomanField, RomanSummary, RomanTarget, TargetDetail } from "../api/types";
import { RomanSky } from "../components/RomanSky";
import { TargetCard } from "../views/Target";
import { RomanPage } from "../views/Roman";

// React warns unless the environment says it runs inside act()
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement;
let root: Root;
let at = "";

function Where() {
  at = useLocation().pathname;
  return null;
}

const show = (node: React.ReactNode) =>
  act(async () =>
    root.render(
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <Where />
        {node}
      </MemoryRouter>,
    ),
  );
const button = (name: RegExp) =>
  [...host.querySelectorAll("button")].find((b) => name.test(b.textContent ?? ""))!;

beforeEach(() => {
  // jsdom draws nothing; the map is told so quietly instead of logging that it cannot
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});

/** A panel 100 arcminutes to each side, drawn 480 px wide: one arcminute is 2.4 px, and the
    middle star is at 240, 240. East is to the left. */
const field: RomanField = {
  key: "test",
  title: "Test field",
  ra: 0,
  dec: 0,
  half: 100,
  imaged: 1,
  outlines: [],
  stars: [
    ["Middle", 0, 0, 3],
    ["East of it", 50, 5, 0],
    ["North of it", 0, 50, 0],
  ],
};

describe("the map by keyboard and by pointer", () => {
  const plot = () => host.querySelector<HTMLElement>(".sky__plot")!;
  const readout = () => host.querySelector(".sky__readout")!;
  const key = (name: string) =>
    act(async () =>
      plot().dispatchEvent(new KeyboardEvent("keydown", { key: name, bubbles: true, cancelable: true })),
    );
  const point = (type: string, x: number, y: number, pointerType = "mouse", button = 0) =>
    act(async () => {
      host.querySelector("canvas")!.dispatchEvent(
        new PointerEvent(type, { clientX: x, clientY: y, pointerType, button, bubbles: true }),
      );
    });

  beforeEach(() => show(<RomanSky field={field} />));

  it("is a tab stop whose arrow keys walk from star to star and whose Enter opens one", async () => {
    expect(plot().tabIndex).toBe(0);
    await key("ArrowRight");
    expect(readout().textContent).toContain("Middle");
    await key("ArrowLeft");
    expect(readout().textContent).toContain("East of it");
    await key("Enter");
    expect(at).toBe("/target/East%20of%20it");
  });

  it("names the star for a screen reader as it changes", () => {
    expect(readout().getAttribute("role")).toBe("status");
  });

  it("opens the star a mouse clicked, and not the one a drag happened to end on", async () => {
    await point("pointerdown", 10, 10);
    await point("pointerup", 240, 240);
    await point("click", 240, 240);
    expect(at).toBe("/");
    await point("pointerdown", 241, 240);
    await point("pointerup", 241, 240);
    await point("click", 241, 240);
    expect(at).toBe("/target/Middle");
  });

  it("does not open a page for the button that opens the browser's menu", async () => {
    await point("pointerdown", 240, 240, "mouse", 2);
    await point("pointerup", 240, 240, "mouse", 2);
    expect(at).toBe("/");
  });

  it("only names the star a finger tapped, and offers its page below", async () => {
    await point("pointerdown", 240, 240, "touch");
    await point("pointerup", 240, 240, "touch");
    await point("click", 240, 240, "touch");
    expect(at).toBe("/");
    expect(readout().querySelector("a")!.getAttribute("href")).toBe("/target/Middle");
  });
});

describe("a planet's list of Roman files", () => {
  it("is asked for by the planet's name, which a nightly rebuild does not hand to another", async () => {
    const files = vi.spyOn(client, "getTargetRoman").mockReturnValue(new Promise(() => {}));
    const detail = Object.values(
      (targets as unknown as { targets: Record<string, TargetDetail> }).targets,
    ).find((d) => d.roman)!;
    await show(<TargetCard detail={detail} />);
    await act(async () => button(/List the files/).click());
    expect(files).toHaveBeenCalledWith(detail.candidate.name, 20, 0);
  });
});

describe("the list of imaged stars", () => {
  it("links a star and each of its planets by name, for the same reason", async () => {
    const { summary, targets: lists } = roman as unknown as {
      summary: RomanSummary;
      targets: Record<string, RomanTarget[]>;
    };
    const two = lists.planets.find((r) => r.candidates.length === 2)!;
    vi.spyOn(client, "getRomanSky").mockReturnValue(new Promise(() => {}));
    vi.spyOn(client, "getRomanTargets").mockResolvedValue({
      kind: "planets",
      rows: [two],
      total: 1,
      limit: 25,
      offset: 0,
    });
    await show(<RomanPage s={summary} />);
    const row = [...host.querySelectorAll("tbody tr")].find((tr) => tr.textContent?.includes(two.host))!;
    const [first, second] = two.candidates.map((c) => `/target/${encodeURIComponent(c.name)}`);
    expect([...row.querySelectorAll("a")].map((a) => a.getAttribute("href"))).toEqual([first, first, second]);
  });
});

describe("the observing programs", () => {
  const summary = (roman as unknown as { summary: RomanSummary }).summary;
  const rows = () => [...host.querySelectorAll("tbody tr")].map((tr) => tr.textContent ?? "");

  it("are named with their IDs, the largest first and every one on request", async () => {
    vi.spyOn(client, "getRomanSky").mockReturnValue(new Promise(() => {}));
    vi.spyOn(client, "getRomanTargets").mockReturnValue(new Promise(() => {}));
    await show(<RomanPage s={summary} />);
    expect(rows()).toHaveLength(5);
    await act(async () => button(/Show all/).click());
    expect(rows()).toHaveLength(summary.programs.length);
    summary.programs.forEach((p, i) => {
      expect(rows()[i]).toContain(p.title);
      expect(rows()[i]).toContain(String(p.program));
    });
  });
});
