import { Suspense, useEffect, useLayoutEffect, useState } from "react";
import { NavLink, Route, Routes, useLocation } from "react-router-dom";
import { getStats, MOCK } from "./api/client";
import { useApi } from "./hooks/useApi";
import { useRouteScroll } from "./hooks/useRouteScroll";
import { compact, fmtInt } from "./lib/format";
import { Colophon } from "./components/Colophon";
import { RouteMeta } from "./components/RouteMeta";
import { SourceBadge } from "./components/SourceBadge";
import { Loading } from "./components/States";
import { endTour, maybeAutoStartTour, startTour } from "./lib/tour";
import { revealFocus, revealView } from "./lib/revealFocus";
import { PAGES } from "./pages";

const NAV = [
  { to: "/", idx: "00", name: "Overview", end: true },
  { to: "/search", idx: "01", name: "Search", end: false },
  { to: "/conflicts", idx: "02", name: "Conflicts", end: false },
  { to: "/papers", idx: "03", name: "New papers", end: false },
  { to: "/lightcurves", idx: "04", name: "Light curves", end: false },
  { to: "/followup", idx: "05", name: "Follow-up", end: false },
  { to: "/planets", idx: "06", name: "Famous planets", end: false },
  { to: "/roman", idx: "07", name: "Roman telescope", end: false },
  { to: "/about", idx: "08", name: "About", end: false },
];

function Clock() {
  // the build draws every page once (firstPaint.tsx), and has no time to give: the clock starts here
  const [now, setNow] = useState(() => (typeof window === "undefined" ? null : new Date()));
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(id);
  }, []);
  const p = (x: number) => String(x).padStart(2, "0");
  const stamp = now
    ? `${now.getUTCFullYear()}-${p(now.getUTCMonth() + 1)}-${p(now.getUTCDate())} ${p(
        now.getUTCHours(),
      )}:${p(now.getUTCMinutes())}:${p(now.getUTCSeconds())}`
    : "····-··-·· ··:··:··";
  return (
    // no work for a browser that translates the page: it would send off every second
    <div className="topbar__clock" translate="no">
      <span className="tele__k">{MOCK ? "mock · utc" : "live · utc"}</span>
      <span className="tele__v num">{stamp}</span>
    </div>
  );
}

function Telemetry() {
  const stats = useApi(() => getStats(), []);
  const s = stats.data;
  // Takes the raw count: the chip shows it compacted, the title carries the exact figure.
  const chip = (k: string, n: number | undefined, cls = "") => (
    <div className="tele">
      <span className="tele__k">{k}</span>
      <span className={`tele__v ${cls}`} title={n === undefined ? undefined : fmtInt(n)}>
        {n === undefined ? "····" : compact(n)}
      </span>
    </div>
  );
  return (
    <div className="topbar__tele">
      {chip("candidates", s?.candidates)}
      {chip("host stars", s?.stars)}
      {chip("assertions", s?.source_assertions, "is-signal")}
      {chip("disposition conflicts", s?.conflicts.disposition, "is-conflict")}
    </div>
  );
}

export default function App() {
  const location = useLocation();
  // ahead of useRouteScroll: an open tour holds the focus, and the new page's heading is to have it
  useLayoutEffect(() => endTour(), [location]);
  useRouteScroll();
  useEffect(() => maybeAutoStartTour(), []);
  useEffect(() => revealFocus(), []);
  useLayoutEffect(() => revealView(), [location.pathname]);

  return (
    <div className="app">
      <RouteMeta />
      {/* the first stop of the keyboard: past the tour and every view, on every page */}
      <a
        className="skip"
        href="#main"
        onClick={(e) => {
          // the address stays as it is: "#main" in it would be one more step for Back
          e.preventDefault();
          document.getElementById("main")?.focus();
        }}
      >
        Skip to the content
      </a>
      <header className="topbar">
        <div className="topbar__brand">
          <span className="topbar__mark">
            <span className="dot" aria-hidden="true" />
            ExoDossier
          </span>
          <span className="topbar__sub">Conflict Explorer · Read-only</span>
        </div>
        <Telemetry />
        <Clock />
        <button
          type="button"
          className="topbar__help"
          onClick={() => startTour()}
          title="Replay the intro tour"
          aria-label="Replay the intro tour"
        >
          <span aria-hidden="true">?</span>
          <span className="topbar__help-word tele__k" aria-hidden="true">
            Tour
          </span>
        </button>
      </header>

      <nav className="rail" aria-label="Views">
        <div className="rail__nav" data-tour="nav">
          {NAV.map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              end={n.end}
              data-tour={n.to === "/followup" ? "followup" : undefined}
              className={({ isActive }) => `navlink${isActive ? " is-active" : ""}`}
            >
              <span className="navlink__idx num">{n.idx}</span>
              <span className="navlink__name">{n.name}</span>
            </NavLink>
          ))}
        </div>
        <div className="rail__foot">
          <span className="label">Provenance</span>
          <div className="srckey">
            <SourceBadge source="exofop_toi" />
            <SourceBadge source="exofop_ctoi" />
            <SourceBadge source="nea_toi" />
            <SourceBadge source="ps" />
            <SourceBadge source="pscomppars" />
            <SourceBadge source="koi" />
          </div>
          {MOCK ? <span className="hint">Fixtures — API offline</span> : null}
        </div>
      </nav>

      <main className="main" id="main" tabIndex={-1}>
        <Suspense fallback={<Loading label="Loading view" rows={6} />}>
          <Routes>
            {Object.entries(PAGES).map(([path, { View }]) => (
              <Route key={path} path={path} element={<View />} />
            ))}
          </Routes>
        </Suspense>
        <Colophon />
      </main>
    </div>
  );
}
