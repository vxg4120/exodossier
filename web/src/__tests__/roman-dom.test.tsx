// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import roman from "../api/fixtures/roman.json";
import targets from "../api/fixtures/targets.json";
import * as client from "../api/client";
import type { RomanSummary, RomanTarget, TargetDetail } from "../api/types";
import { TargetCard } from "../views/Target";
import { RomanPage } from "../views/Roman";

// React warns unless the environment says it runs inside act()
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement;
let root: Root;

const show = (node: React.ReactNode) =>
  act(async () =>
    root.render(
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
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
