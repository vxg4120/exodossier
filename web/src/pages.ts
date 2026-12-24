import { matchRoutes } from "react-router-dom";
import { lazyView, type View } from "./lib/lazyView";

export interface Page {
  View: View;
  /** The file of the view in src/views. Its script has a name of its own in every build, which the
      build looks up here (vite.config.ts). */
  file: string;
  /** What the page asks the API for first, written as the app writes it. The server has the browser
      ask for it before the app is there (api/first_paint.py), and the app picks the answers up
      (firstData in api/client.ts). `:name` stands for a part of the page's address, and in a query
      for a parameter of it. An ask with values of its own in the query is for the plain address. */
  asks: readonly string[];
}

// each view has a file of its own, so a page loads its code and no other's
const Overview = lazyView(() => import("./views/Overview").then((m) => m.Overview));
const Search = lazyView(() => import("./views/Search").then((m) => m.Search));
const Target = lazyView(() => import("./views/Target").then((m) => m.Target));
const Conflicts = lazyView(() => import("./views/Conflicts").then((m) => m.Conflicts));
const Papers = lazyView(() => import("./views/Papers").then((m) => m.Papers));
const Lightcurves = lazyView(() => import("./views/Lightcurves").then((m) => m.Lightcurves));
const FollowUp = lazyView(() => import("./views/FollowUp").then((m) => m.FollowUp));
const Planets = lazyView(() => import("./views/Planets").then((m) => m.Planets));
const Roman = lazyView(() => import("./views/Roman").then((m) => m.Roman));
const About = lazyView(() => import("./views/About").then((m) => m.About));
const NotFound = lazyView(() => import("./views/NotFound").then((m) => m.NotFound));

/** Every page by its pattern, as in the server's route table (public/seo-routes.json). */
export const PAGES: Readonly<Record<string, Page>> = {
  "/": {
    View: Overview,
    file: "Overview",
    asks: ["/stories", "/conflicts?type=disposition&limit=3&offset=0"],
  },
  "/search": { View: Search, file: "Search", asks: [] },
  "/target/:id": { View: Target, file: "Target", asks: ["/target/:id"] },
  "/conflicts": {
    View: Conflicts,
    file: "Conflicts",
    asks: ["/conflicts?type=disposition&limit=40&offset=0"],
  },
  "/papers": { View: Papers, file: "Papers", asks: ["/papers"] },
  "/lightcurves": {
    View: Lightcurves,
    file: "Lightcurves",
    asks: ["/lightcurves/summary", "/lightcurves/results?limit=40&offset=0"],
  },
  "/followup": {
    View: FollowUp,
    file: "FollowUp",
    asks: ["/twoskies/congestion-astronomy", "/twoskies/targets"],
  },
  "/planets": { View: Planets, file: "Planets", asks: ["/planets/famous"] },
  "/roman": {
    View: Roman,
    file: "Roman",
    // and /roman/sky, which is as long as all scripts together, and is drawn further down
    asks: ["/roman", "/roman/targets?kind=planets&limit=25&offset=0"],
  },
  "/about": { View: About, file: "About", asks: ["/attribution"] },
  "*": { View: NotFound, file: "NotFound", asks: [] },
};

/** What the frame around every page asks for. */
export const FRAME_ASKS: readonly string[] = ["/stats"];

const ROUTES = Object.keys(PAGES).map((path) => ({ path }));

/** The page at an address, as the router picks it. */
export function pageAt(pathname: string): Page {
  const route = matchRoutes(ROUTES, pathname)?.[0].route.path ?? "*";
  return PAGES[route];
}
