/* =============================================================================
   First-visit guided tour (driver.js — MIT-licensed, ~5kb). A short, jargon-light
   walkthrough of the Overview page: it auto-runs once (gated by a localStorage
   flag) and can be replayed anytime from the "?" button in the top bar.
   The popover is repainted for the terminal palette in theme.css (.exo-tour).
   ============================================================================= */
import { driver, type Driver, type DriveStep } from "driver.js";
import "driver.js/dist/driver.css";

const TOUR_FLAG = "exo_tour_done";

const STEPS: DriveStep[] = [
  {
    popover: {
      title: "Welcome to ExoDossier",
      description:
        "It surfaces where the exoplanet archives disagree about the same planet — with provenance for every value. Here's a 20-second tour.",
    },
  },
  {
    element: '[data-tour="stats"]',
    popover: {
      title: "What changed lately",
      description:
        "How many planets NASA lists as confirmed, how many TESS candidates still wait for a verdict, and how many the follow-up working group confirmed or ruled out since the first snapshot. The stories below show the details.",
      side: "bottom",
      align: "start",
    },
  },
  {
    element: '[data-tour="dramatic"]',
    popover: {
      title: "The sharpest disagreements",
      description:
        "Candidates that one catalog lists as a confirmed or known planet and another calls a false positive, which is the starkest form of “nobody agrees on a planet.” Click one to see who said what.",
      side: "left",
      align: "start",
    },
  },
  {
    element: '[data-tour="nav"]',
    popover: {
      title: "Where to go",
      description:
        "Search finds any star or candidate · Conflicts lists where the archives disagree on disposition, planet radius, orbital period and host temperature · Follow-up checks it against tonight's sky.",
      side: "right",
      align: "start",
    },
  },
  {
    element: '[data-tour="followup"]',
    popover: {
      title: "Follow-up",
      description:
        "Confirming a candidate from the ground? Check which satellites cross its line of sight during your observation — before you book the telescope.",
      side: "right",
      align: "center",
    },
  },
  {
    popover: {
      title: "That's the tour",
      description:
        "Everything is read-only and every value is cited to its source. MIT-licensed — contributions welcome. Press the “?” in the top bar to replay this anytime.",
    },
  },
];

/** Under 900px the rail is a horizontal strip under the top bar that scrolls sideways, so the
    nav and Follow-up anchors may sit off-screen in it: scroll the anchor into the strip before
    driver measures it, and point the popover down instead of right. */
function stepsForViewport(): DriveStep[] {
  if (!window.matchMedia("(max-width: 900px)").matches) return STEPS;
  return STEPS.map((step) => {
    if (step.element !== '[data-tour="nav"]' && step.element !== '[data-tour="followup"]') {
      return step;
    }
    const inline: ScrollLogicalPosition = step.element === '[data-tour="nav"]' ? "start" : "center";
    return {
      ...step,
      popover: { ...step.popover, side: "bottom", align: "start" },
      onHighlightStarted: (el) => el?.scrollIntoView({ block: "nearest", inline }),
    };
  });
}

/** The tour started last. One that the visitor has closed can stay here: to destroy it again does
    nothing. */
let running: Driver | null = null;
/** Ends the wait of a first visit's tour that has not begun yet. */
let stopWaiting = () => {};

/** Close the tour, or call it off while it still waits for the page. App does this on every
    navigation: the steps invite a click on the links they point at, and the overlay would lie over
    the page that opens. */
export function endTour(): void {
  stopWaiting();
  running?.destroy();
  running = null;
}

/** Build and run the tour. Safe to call repeatedly (each call is a fresh instance, in place of one
    that is open or about to open). */
export function startTour(): void {
  endTour();
  try {
    localStorage.setItem(TOUR_FLAG, "1");
  } catch {
    /* ignore */
  }
  running = driver({
    showProgress: true,
    animate: true,
    overlayColor: "#05070a",
    overlayOpacity: 0.72,
    stagePadding: 6,
    stageRadius: 4,
    popoverClass: "exo-tour",
    progressText: "{{current}} / {{total}}",
    nextBtnText: "Next →",
    prevBtnText: "← Back",
    doneBtnText: "Done",
  });
  running.setSteps(stepsForViewport());
  running.drive();
}

/** Poll briefly for an anchor to mount (Overview data is async), then run once. */
function whenReady(selectors: string[], run: () => void, tries = 80): () => void {
  // Waits for the anchors to mount (Overview data is async; a cold API can take seconds) and
  // gives up quietly when they never appear, rather than driving a tour whose steps point at
  // nothing. Returns a cancel for the caller's unmount (StrictMode mounts twice in dev).
  let timer = 0;
  const tick = (left: number) => {
    if (selectors.every((sel) => document.querySelector(sel))) {
      run();
      return;
    }
    if (left <= 0) return;
    timer = window.setTimeout(() => tick(left - 1), 150);
  };
  tick(tries);
  return () => window.clearTimeout(timer);
}

/** Auto-start on the first visit only, and only on the Overview landing page. Returns a cancel
    so navigating away (or an unmount) stops the wait. */
export function maybeAutoStartTour(): () => void {
  try {
    if (localStorage.getItem(TOUR_FLAG)) return () => {};
  } catch {
    return () => {}; // storage blocked → don't nag, don't crash
  }
  if (window.location.pathname !== "/") return () => {};
  stopWaiting = whenReady(['[data-tour="stats"]', '[data-tour="dramatic"]'], startTour);
  return stopWaiting;
}
