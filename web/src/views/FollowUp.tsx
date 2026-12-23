import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  getCongestionAstronomy,
  getPasses,
  getTargets,
  SITES,
  type CongestionAstronomy,
  type PassesResponse,
  type SatPass,
  type SiteOption,
  type TargetsResponse,
  type TwoSkyTarget,
} from "../api/twoskies";
import { useApi, type AsyncState } from "../hooks/useApi";
import { dispositionMeta } from "../lib/dispositions";
import {
  fromField,
  MINUTES,
  readQuestion,
  toField,
  WITHIN_DEG,
  writeQuestion,
  type Question,
} from "../lib/forecast";
import { compact, fmtDateTime, fmtInt } from "../lib/format";
import { planetPath } from "../lib/planetLink";
import {
  altitude,
  culmination,
  DARK_SUN_ALT_DEG,
  MIN_ALT_DEG,
  nextDarkWindow,
  nextEvening,
  noonBefore,
  ofDate,
  PLAN_ALT_DEG,
  solarTime,
  sunAltitude,
  type DarkWindow,
  type SkyPoint,
} from "../lib/sky";
import { Panel } from "../components/Panel";
import { StatTile } from "../components/StatTile";
import { CongestionHeatmap } from "../components/CongestionHeatmap";
import { DataTable, type Column } from "../components/DataTable";
import { Fold } from "../components/Fold";
import { Async, EmptyState, ErrorState, Loading } from "../components/States";

/** The observatory a target starts on: the first preset it climbs well clear of the horizon at.
    Kitt Peak comes first, and a southern planet never rises there. */
export function defaultSite(target: SkyPoint): SiteOption {
  return SITES.find((s) => culmination(target, s) >= 30) ?? SITES[0];
}

/** ISO "…Z" -> "HH:MM:SS" UTC. */
function hms(iso: string): string {
  const d = new Date(iso);
  const p = (x: number) => String(x).padStart(2, "0");
  return `${p(d.getUTCHours())}:${p(d.getUTCMinutes())}:${p(d.getUTCSeconds())}`;
}
const hm = (iso: string) => hms(iso).slice(0, 5);

export interface PassState {
  loading: boolean;
  data: PassesResponse | null;
  error: string | null;
  /** A forecast was on screen when a setting changed: the slot says so, not "no forecast yet". */
  stale: boolean;
}

/** What the forecast slot becomes when a setting changes under it: a forecast on screen goes,
    and the slot says the settings changed; an error or a run in flight goes without that word;
    an idle slot is untouched. Exported for its unit test. */
export function afterSettingsChange(p: PassState): PassState {
  return p.data || p.error || p.loading
    ? { loading: false, data: null, error: null, stale: Boolean(p.data) }
    : p;
}

const deg = (x: number) => `${Math.round(x)}°`;
const height = (x: number) => (x < 0 ? `${deg(-x)} below the horizon` : `${deg(x)} up`);
const utc = (ms: number) => fmtDateTime(new Date(ms).toISOString());

/** How many of the satellites that crossed can leave a streak, and what becomes of the others. */
function streakSentence(n: number, streaks: number, within: string, allDark: boolean): string {
  const others = n - streaks;
  const hidden = `in the Earth's shadow${allDark ? "" : " or while the sky is bright"}`;
  if (n === 0) return `No satellite comes ${within} while it is up.`;
  if (n === 1) {
    return others
      ? `The one satellite that comes ${within} cannot leave a streak: it crosses ${hidden}.`
      : `The one satellite that comes ${within} can leave a streak.`;
  }
  if (others === 0) return `All ${fmtInt(n)} satellites that come ${within} can leave a streak.`;
  if (streaks === 0) {
    return `None of the ${fmtInt(n)} satellites that come ${within} can leave a streak: they cross ${hidden}.`;
  }
  const rest = others === 1 ? "The other one crosses" : `The other ${fmtInt(others)} cross`;
  return `${fmtInt(streaks)} of the ${fmtInt(n)} satellites that come ${within} can leave a streak. ${rest} ${hidden}.`;
}

/** For how many days ahead the forecast can tell the satellites apart. Their orbits are measured
    anew every day, and Starlinks correct theirs all the time. */
const FORESEEN_DAYS = 7;

/** What a forecast of a night that is further off is good for; null for one that is near. The next
    dark window of a target can be months away, and one press asks for its forecast. */
export function farAhead(start: number, now: number): string | null {
  const days = Math.round((start - now) / 86_400_000);
  if (!(days > FORESEEN_DAYS)) return null;
  return (
    `This window is ${days} days off, so the forecast shows roughly how many satellites cross, not ` +
    "which ones or when. Run it again shortly before."
  );
}

export interface SkyLine {
  text: string;
  /** Epoch ms at which the next dark window with the target up begins, when this one is not that. */
  next?: number;
  /** An observatory the target does rise at, when it never does at this one. */
  better?: SiteOption;
}

/** The line under the form. Before a forecast: how the sky stands at the chosen start, so that a
    start in daylight or with the target down shows before it is run, with the next one that
    would do. After it: what the forecast found, daylight first. `from` is where the search for
    the next one begins; when that is after the window, the window is over, as it is for whoever
    opens the forecast a week later. Exported for its unit test. */
export function skyLine(
  target: SkyPoint & { host: string },
  site: SiteOption,
  start: number,
  minutes: number,
  data: PassesResponse | null,
  from = start,
): SkyLine {
  const { host } = target;
  const next = () => {
    const dark = nextDarkWindow(target, site, from, minutes);
    // the window at hand is all there is of a target that is up for less than it lasts
    return dark === null || dark.from === start ? undefined : dark;
  };
  const later = (dark: DarkWindow | undefined, subject = host) =>
    dark
      ? ` ${subject} is next up in the dark on ${utc(dark.from).replace(" ", " from ")} to ${utc(dark.to).slice(-5)} UTC.`
      : "";
  const isOver = from >= start + minutes * 60_000;
  const over = isOver ? "This window is over. " : "";
  /** What needs no other window, unless this one is over. */
  const good = (text: string): SkyLine => {
    if (!isOver) return { text };
    const at = next();
    return { text: `${over}${text}${later(at)}`, next: at?.from };
  };

  // unless the forecast caught it in the few minutes for which it is just above the limit
  if (!data?.target_visible && culmination(ofDate(target, start), site) <= PLAN_ALT_DEG) {
    const better = defaultSite(target);
    return {
      text: `${host} never climbs above ${MIN_ALT_DEG}° at ${site.place}. It does at ${better.place}.`,
      better,
    };
  }

  if (data?.target_visible) {
    const { n_found: n, n_streaks: streaks, dark_parts: parts, sun_alt_deg: sun } = data;
    const within = `within ${data.sep_deg}° of ${host}`;
    if (streaks === undefined || sun === undefined) {
      return { text: `${fmtInt(n)} satellites come ${within} while it is up.` };
    }
    if (!data.dark && !parts?.length) {
      const day = sun.start > 0 && sun.end > 0;
      const why = day
        ? `It is daytime at ${site.place} for this whole window`
        : `The sky at ${site.place} does not get dark in this window`;
      // in twilight a bright satellite can still leave one
      const none = day
        ? "Nothing can leave a streak then."
        : `The forecast counts a streak only when the Sun is more than ${-DARK_SUN_ALT_DEG}° down.`;
      const at = next();
      return {
        text: `${over}${why}: the Sun is ${height(sun.start)} at the start and ${height(sun.end)} at the end. ${none}${later(at)}`,
        next: at?.from,
      };
    }
    if (data.dark) return good(streakSentence(n, streaks, within, true));
    const when = parts!.map((p) => `${hm(p.start_utc)} to ${hm(p.end_utc)}`).join(" and ");
    const at = next();
    return {
      text: `${over}The sky at ${site.place} is dark for only part of this window, ${when} UTC. ${streakSentence(n, streaks, within, false)}${later(at)}`,
      next: at?.from,
    };
  }

  const high = altitude(target, site, start);
  const sun = sunAltitude(site, start);
  const up = high >= MIN_ALT_DEG;
  const dark = sun < DARK_SUN_ALT_DEG;
  if (up && dark) {
    return good(`At this start ${host} is ${deg(high)} up at ${site.place} and the sky is dark.`);
  }
  const at = next();
  if (up) {
    const light = sun > 0 ? `it is daytime at ${site.place}` : `the sky at ${site.place} is not dark`;
    return { text: `${over}At this start ${light}: the Sun is ${height(sun)}.${later(at)}`, next: at?.from };
  }
  // floored, so that 19.6 degrees never reads as "20° up, below 20°"
  const low =
    high < 0
      ? `below the horizon at ${site.place}`
      : `only ${Math.floor(high)}° up at ${site.place}, and the forecast needs ${MIN_ALT_DEG}°`;
  return { text: `${over}At this start ${host} is ${low}.${later(at, "It")}`, next: at?.from };
}

/** Whether a pass can leave a streak, in the table's words. */
function streak(p: SatPass): string {
  if (!p.dark) return "no, sky bright";
  return p.sunlit ? "possible" : "no, in shadow";
}

const STREAK_COLUMN: Column<SatPass> = {
  key: "streak",
  header: "Streak",
  render: (r) => (
    <span className={r.sunlit && r.dark ? "ts-streak is-possible" : "ts-streak"}>{streak(r)}</span>
  ),
};

const PASS_COLUMNS: Column<SatPass>[] = [
  { key: "norad", header: "NORAD", num: true, render: (r) => <span className="num">{r.norad}</span> },
  { key: "name", header: "Object", render: (r) => r.name },
  { key: "operator", header: "Operator", render: (r) => r.operator ?? <span className="dash">—</span> },
  {
    key: "sep",
    header: "Closest sep",
    num: true,
    render: (r) => <span className="num">{r.closest_sep_deg.toFixed(2)}°</span>,
  },
  { key: "alt", header: "Elev", num: true, render: (r) => <span className="num">{r.alt_deg.toFixed(0)}°</span> },
  { key: "alt_km", header: "Orbit", num: true, render: (r) => <span className="num">{fmtInt(Math.round(r.alt_km))} km</span> },
  { key: "time", header: "Time UTC", num: true, render: (r) => <span className="num">{hms(r.time_utc)}</span> },
];
/** ... and what a streak needs, when the API says. */
const LIT_COLUMNS = [...PASS_COLUMNS.slice(0, 2), STREAK_COLUMN, ...PASS_COLUMNS.slice(2)];

export function FollowUp() {
  const [params, setParams] = useSearchParams();
  const congestion = useApi(() => getCongestionAstronomy(), []);
  const targets = useApi(() => getTargets(), []);

  // Every arrival at an address opens the form anew on what it asks, and Back and the menu's own link
  // to this page are arrivals too. A forecast run here is written into the address as well, and that
  // is none: the form goes on as it is.
  const here = params.toString();
  const written = useRef<string | null>(null);
  const arrival = useRef({ here, params, count: 0 });
  if (here !== arrival.current.here) {
    const { count } = arrival.current;
    arrival.current =
      here === written.current ? { ...arrival.current, here } : { here, params, count: count + 1 };
    written.current = null;
  }
  const question = readQuestion(arrival.current.params);

  return (
    <div className="view fadein">
      <header className="vhead">
        <div>
          <h1 className="vhead__title">Follow-up · Two Skies</h1>
          <p className="vhead__desc">
            You confirm a TESS candidate from the ground — and you are no longer alone under the sky.
            This bridge joins ExoDossier&rsquo;s exoplanet hosts to the live satellite catalog and asks
            the follow-up observer&rsquo;s question: when you point a telescope at one of these
            candidates to vet it, which satellites cross its line of sight during your window — and who
            owns them.
          </p>
        </div>
      </header>

      {/* A visitor handed over from a planet's page came for the forecast, so it is the first thing
          here for them: it stood one screen down, three on a phone, and nothing above it named the
          planet. */}
      {question.target ? null : <CrowdedSky congestion={congestion} />}
      <Forecaster
        key={arrival.current.count}
        question={question}
        targets={targets}
        onRun={(q) => {
          const next = writeQuestion(q);
          if (next.toString() === here) return;
          written.current = next.toString();
          setParams(next, { replace: true });
        }}
      />
      {question.target ? <CrowdedSky congestion={congestion} /> : null}
    </div>
  );
}

/** What the forecast can say and what it cannot: a point each, and the reason behind it. */
const CAVEATS: { point: string; why: ReactNode }[] = [
  {
    point: "TESS itself is largely immune.",
    why: (
      <>
        It observes from a high lunar-resonant orbit far above LEO. This tool is for{" "}
        <strong>ground-based follow-up</strong> — the TFOP network and wide surveys that confirm TESS
        candidates from Earth.
      </>
    ),
  },
  {
    point: "Positions are approximate.",
    why:
      "The element sets are refreshed from CelesTrak twice a day and from Space-Track once a day, and " +
      "most were fitted within the last day or two. Each one is still propagated forward from its own " +
      "epoch, so positions drift by arcminutes to degrees, and by more the further ahead the start is. " +
      "They are good for “roughly which objects cross this patch of sky,” not for collision-grade work.",
  },
  {
    point: "Every crossing is followed to the second.",
    why:
      "Each LEO payload whose path comes within the threshold while the target is up is listed once, at " +
      "its closest approach. Rocket stages and debris are left out. The target’s catalog position is " +
      "carried from the year 2000 to the date of the forecast, and refraction is ignored.",
  },
  {
    point: "A streak needs a sunlit satellite and a dark sky.",
    why:
      "Both are checked at each closest approach: whether the satellite is in the Earth’s shadow, and " +
      "whether the Sun is more than 12° below the site’s horizon. How bright a streak would be is not " +
      "estimated: a pass near the line of sight is a plausible contaminant, not a certainty.",
  },
];

function Caveats() {
  return (
    <div className="ts-caveat">
      <span className="ts-caveat__title">Read this first — honest caveats</span>
      <ul>
        {CAVEATS.map(({ point, why }) => (
          <li key={point}>
            <Fold point={<strong>{point}</strong>}>{why}</Fold>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** The form and its forecast. It opens on the question that the address asks, and runs it when that
    is a whole one. */
function Forecaster({
  question,
  targets,
  onRun,
}: {
  question: Question;
  targets: AsyncState<TargetsResponse>;
  onRun: (asked: Parameters<typeof writeQuestion>[0]) => void;
}) {
  const [came] = useState(question);
  const prefill = came.target;
  const [selected, setSelected] = useState<number>(0);
  // Null until the visitor chooses: the observatory then follows the target, and the start is
  // 22:00 on that observatory's own solar clock.
  const [pickedSite, setPickedSite] = useState<string | null>(came.site);
  const [editedWhen, setEditedWhen] = useState<string | null>(came.start);
  const [now] = useState(() => Date.now());
  const [windowMin, setWindowMin] = useState<number>(came.minutes);
  const [sepDeg, setSepDeg] = useState<number>(came.within);
  const [passes, setPasses] = useState<PassState>({
    loading: false,
    data: null,
    error: null,
    stale: false,
  });
  // The start field's own validation message: a form slip is not a lost signal, so it never
  // goes through the fetch-error state (and its Retry).
  const [formError, setFormError] = useState<string | null>(null);
  const whenRef = useRef<HTMLInputElement>(null);
  const siteRef = useRef<HTMLSelectElement>(null);
  const runRef = useRef<HTMLButtonElement>(null);

  const targetList = useMemo(
    () => (prefill ? [prefill, ...(targets.data?.targets ?? [])] : targets.data?.targets ?? []),
    [prefill, targets.data],
  );
  const famous = useMemo(() => targetList.filter((t) => t.category === "famous"), [targetList]);
  const conflict = useMemo(() => targetList.filter((t) => t.category === "conflict"), [targetList]);
  const current: TwoSkyTarget | undefined = targetList[selected];
  const site =
    SITES.find((s) => s.key === pickedSite) ?? (current ? defaultSite(current) : SITES[0]);
  const when = editedWhen ?? toField(nextEvening(site, now));
  const start = fromField(when);

  // A forecast belongs to the target, start, site and window it was run with: when any of them
  // changes the old table goes, so the hint line above it can never describe another target's
  // passes — and the slot says the settings changed, so a forecast never vanishes without a word.
  const currentKey = current ? `${selected}:${current.ra_deg},${current.dec_deg}` : "";
  // Each run carries this nonce; a change to the query bumps it, so a forecast still in flight
  // for the previous target, start, site or window is dropped when it lands instead of shown.
  const runId = useRef(0);
  useEffect(() => {
    runId.current += 1;
    setPasses(afterSettingsChange);
  }, [currentKey, when, site.key, windowMin, sepDeg]);
  // The button beside the next dark window sets the start and asks for its forecast in one press.
  // This runs after the effect above has cleared the last one, with the new start in hand. An
  // address that asks for one forecast has it run at once.
  const [asked, setAsked] = useState(prefill && came.start ? 1 : 0);
  useEffect(() => {
    if (asked) launch();
  }, [asked]);

  function run() {
    // a run in flight ignores the repeat press; the button stays enabled so it keeps focus
    if (!passes.loading) launch();
  }

  function launch() {
    if (!current) return;
    if (Number.isNaN(start)) {
      setFormError("Enter a start date and time first.");
      whenRef.current?.focus();
      return;
    }
    const iso = new Date(start).toISOString();
    const mine = ++runId.current;
    onRun({ target: current, site: site.key, start: when, minutes: windowMin, within: sepDeg });
    setPasses({ loading: true, data: null, error: null, stale: false });
    getPasses({ ra: current.ra_deg, dec: current.dec_deg, datetime: iso, site: site.key, window_min: windowMin, sep_deg: sepDeg })
      .then((data) => {
        if (mine === runId.current) setPasses({ loading: false, data, error: null, stale: false });
      })
      .catch((e: unknown) => {
        if (mine !== runId.current) return;
        setPasses({
          loading: false,
          data: null,
          error: e instanceof Error ? e.message : "Request failed",
          stale: false,
        });
      });
  }

  // "Next" counts from now while the start is the form's own, and from the noon before a start that
  // was chosen: a target that has set by then is up earlier in the same night. Never from before
  // now: a forecast that was kept for last week is answered with tonight.
  const from = editedWhen === null ? now : Math.max(now, noonBefore(site, start));
  const line = useMemo(
    () =>
      current && !Number.isNaN(start)
        ? skyLine(current, site, start, windowMin, passes.data, from)
        : null,
    [current, site, start, windowMin, passes.data, from],
  );

  const far = farAhead(start, now);

  const optName = (t: TwoSkyTarget) => `${t.host}${t.has_conflict ? "  ⚠ disputed" : ""}`;
  const optLabel = (t: TwoSkyTarget) =>
    `${optName(t)}  ·  ${dispositionMeta(t.disposition).label.toLowerCase()}`;

  return (
    <Panel
      title={prefill && current ? `Line of sight to ${current.host}` : "Line of sight"}
      meta="illustrative · ground-based follow-up"
    >
      <Caveats />

      <Async state={targets} loadingLabel="Loading targets">
        {() => (
          <>
            <div className="ts-form">
              <div className="ts-field ts-field--grow">
                <label className="ts-field__label" htmlFor="ts-target">
                  Exoplanet target
                </label>
                <select
                  id="ts-target"
                  className="ts-select"
                  value={selected}
                  onChange={(e) => setSelected(Number(e.target.value))}
                >
                  {prefill ? (
                    <optgroup label="From the address">
                      <option value={0}>{optName(prefill)}</option>
                    </optgroup>
                  ) : null}
                  <optgroup label="Famous systems">
                    {famous.map((t) => (
                      <option key={t.host} value={targetList.indexOf(t)}>
                        {optLabel(t)}
                      </option>
                    ))}
                  </optgroup>
                  <optgroup label="Conflict-flagged (disputed disposition)">
                    {conflict.map((t) => (
                      <option key={t.host} value={targetList.indexOf(t)}>
                        {optLabel(t)}
                      </option>
                    ))}
                  </optgroup>
                </select>
              </div>

              <div className="ts-field">
                <label className="ts-field__label" htmlFor="ts-when">
                  Start (UTC)
                </label>
                <input
                  id="ts-when"
                  ref={whenRef}
                  className="ts-datetime"
                  type="datetime-local"
                  value={when}
                  aria-invalid={formError ? true : undefined}
                  aria-describedby="ts-when-note"
                  onChange={(e) => {
                    setEditedWhen(e.target.value);
                    setFormError(null);
                  }}
                />
                {formError ? (
                  <p
                    id="ts-when-note"
                    role="alert"
                    className="hint"
                    style={{ color: "var(--err)", margin: 0 }}
                  >
                    {formError}
                  </p>
                ) : (
                  <p id="ts-when-note" className="hint" style={{ margin: 0 }}>
                    {Number.isNaN(start)
                      ? "no start set"
                      : `${fmtDateTime(solarTime(site, start).toISOString())} solar time`}
                  </p>
                )}
              </div>

              <div className="ts-field">
                <label className="ts-field__label" htmlFor="ts-site">
                  Observatory
                </label>
                <select
                  id="ts-site"
                  ref={siteRef}
                  className="ts-select"
                  value={site.key}
                  onChange={(e) => setPickedSite(e.target.value)}
                >
                  {SITES.map((s) => (
                    <option key={s.key} value={s.key}>
                      {s.name}
                    </option>
                  ))}
                </select>
              </div>

              <div className="ts-field">
                <label className="ts-field__label" htmlFor="ts-window">
                  Window
                </label>
                <select
                  id="ts-window"
                  className="ts-select"
                  value={windowMin}
                  onChange={(e) => setWindowMin(Number(e.target.value))}
                >
                  {MINUTES.map((m) => (
                    <option key={m} value={m}>
                      {m} min
                    </option>
                  ))}
                </select>
              </div>

              <div className="ts-field">
                <label className="ts-field__label" htmlFor="ts-sep">
                  Threshold
                </label>
                <select
                  id="ts-sep"
                  className="ts-select"
                  value={sepDeg}
                  onChange={(e) => setSepDeg(Number(e.target.value))}
                >
                  {WITHIN_DEG.map((d) => (
                    <option key={d} value={d}>
                      {d}°
                    </option>
                  ))}
                </select>
              </div>

              <button
                ref={runRef}
                className="btn btn--submit"
                onClick={run}
                disabled={!current}
                aria-busy={passes.loading || undefined}
              >
                {passes.loading ? "Propagating…" : "Run forecast"}
              </button>
            </div>

            {current ? (
              <p className="hint">
                {current.host} · RA <span className="num">{current.ra_deg.toFixed(3)}°</span> / Dec{" "}
                <span className="num">{current.dec_deg.toFixed(3)}°</span>
                {current.candidate_id != null ? (
                  <>
                    {" "}
                    ·{" "}
                    <Link to={planetPath(current, current.candidate)} className="hint">
                      view dossier ›
                    </Link>
                  </>
                ) : null}
                {current.has_conflict ? (
                  <>
                    {" "}
                    · <span className="ts-conflict-dot">⚠ catalogs disagree on disposition</span>
                  </>
                ) : null}
              </p>
            ) : null}

            {/* one line that stays mounted, so a screen reader hears it change: the sky at the
                chosen start, then what the forecast found */}
            <div className={line?.next || line?.better ? "ts-sky ts-sky--note" : "ts-sky"}>
              <p className="ts-sky__line" role="status">
                {line?.text}
                {passes.data?.target_visible && far ? ` ${far}` : null}
              </p>
              {line?.next ? (
                <button
                  className="btn"
                  onClick={() => {
                    setEditedWhen(toField(line.next!));
                    setFormError(null);
                    setAsked((n) => n + 1);
                    // this button goes with the line it belongs to
                    runRef.current?.focus();
                  }}
                >
                  Forecast from {hm(new Date(line.next).toISOString())} UTC
                </button>
              ) : line?.better ? (
                <button
                  className="btn"
                  onClick={() => {
                    setPickedSite(line.better!.key);
                    siteRef.current?.focus();
                  }}
                >
                  Switch to {line.better.place}
                </button>
              ) : null}
            </div>

            <div style={{ marginTop: 14 }}>
              {passes.loading ? (
                <Loading label="SGP4-propagating the LEO catalog" />
              ) : passes.error ? (
                <ErrorState message={passes.error} onRetry={run} />
              ) : passes.data ? (
                <>
                  <p className="hint">
                    The address of this page now asks for this forecast. Save it or send it, and it
                    runs again on the newest element sets.
                  </p>
                  <PassesResult data={passes.data} />
                </>
              ) : passes.stale ? (
                <EmptyState
                  title="Forecast out of date"
                  message="The settings changed since the last run. Run the forecast again for this target, time and window."
                />
              ) : (
                <EmptyState
                  title="No forecast yet"
                  message="Pick a target, time and observatory, then run the forecast."
                />
              )}
            </div>
          </>
        )}
      </Async>
    </Panel>
  );
}

/** How many satellites share the sky with an observer, and where they are. */
function CrowdedSky({ congestion }: { congestion: AsyncState<CongestionAstronomy> }) {
  return (
    <Panel title="The sky is getting crowded" meta="megaconstellations × astronomy">
      <p className="ts-lede">
        Ground-based follow-up and wide-field surveys now share the sky with an exploding population
        of satellites in low Earth orbit (LEO). A single low-orbit shell can hold thousands of
        objects; sunlit satellites leave streaks across exposures and confuse difference-imaging
        pipelines. The{" "}
        <strong>IAU Centre for the Protection of the Dark and Quiet Sky from Satellite
        Constellation Interference (CPS)</strong>{" "}
        coordinates the community response. The density below is a catalog-density proxy, not
        conjunction data.
      </p>

      <Async state={congestion} loadingLabel="Loading congestion field">
        {(c) => {
          const spacex = c.top_operators.find((o) => /spacex/i.test(o.operator));
          // on-orbit payloads against the active satellites in LEO: a share, so never over 100
          const spacexPct =
            spacex && c.leo_objects > 0
              ? Math.min(100, Math.round((100 * spacex.payloads) / c.leo_objects))
              : null;
          const shellMax = Math.max(1, ...c.shells.map((s) => s.objects));
          return (
            <>
              <div className="grid grid--stats">
                <StatTile
                  lead
                  hero
                  label="Active satellites in LEO"
                  value={c.leo_objects}
                  sub={
                    <>
                      peak shell{" "}
                      <span className="num">{fmtInt(c.peak_bin.object_count)}</span> in one 50 km×5°
                      bin
                    </>
                  }
                />
                <StatTile
                  label="Payloads launched"
                  value={c.payloads_launched_1y}
                  sub={
                    <>
                      last year · <span className="num">{fmtInt(c.payloads_launched_30d)}</span> in 30
                      days
                    </>
                  }
                />
                <StatTile
                  label="Largest operator"
                  value={spacex ? spacex.payloads : "—"}
                  sub={
                    spacexPct !== null ? (
                      <>
                        SpaceX payloads on orbit, about <span className="num">{spacexPct}%</span>{" "}
                        of the active satellites in LEO
                      </>
                    ) : (
                      `${spacex ? "SpaceX payloads" : "payloads"} on orbit`
                    )
                  }
                />
                <StatTile
                  label="Catalog objects"
                  value={c.catalog_objects}
                  sub={
                    <>
                      <span className="num" title={fmtInt(c.tracked_with_elements)}>
                        {compact(c.tracked_with_elements)}
                      </span> with live
                      elements
                    </>
                  }
                />
              </div>

              <div className="grid grid--2" style={{ marginTop: "var(--pad)" }}>
                <div>
                  <span className="label">LEO shell occupancy by altitude (km)</span>
                  <div className="ts-shells">
                    {c.shells
                      .filter((s) => s.alt_lo_km < 1400)
                      .map((s) => (
                        <div className="ts-shell" key={s.alt_lo_km}>
                          <span className="ts-shell__k num">
                            {s.alt_lo_km}–{s.alt_hi_km}
                          </span>
                          <span
                            className="ts-shell__bar"
                            style={{ width: `${(100 * s.objects) / shellMax}%` }}
                          />
                          <span className="ts-shell__v num">{fmtInt(s.objects)}</span>
                        </div>
                      ))}
                  </div>
                  <p className="hint">
                    Active satellites per ~200 km altitude band. The occupied shells are where
                    follow-up exposures collect streaks.
                  </p>
                </div>
                <div>
                  <span className="label">Density by altitude × inclination</span>
                  <CongestionHeatmap bins={c.bins} maxAltKm={1250} cellW={12} cellH={8} />
                </div>
              </div>
            </>
          );
        }}
      </Async>
    </Panel>
  );
}

/** What a capped list holds: the API keeps what can leave a streak, then the closest others. */
function cappedNote({ passes, n_found, n_streaks }: PassesResponse): string {
  const shown = passes.length;
  if (!n_streaks) return `Showing the ${shown} closest of ${fmtInt(n_found)} passes.`;
  return n_streaks < shown
    ? `Showing ${shown} of ${fmtInt(n_found)} passes: all ${fmtInt(n_streaks)} that can leave a streak, then the closest of the others.`
    : `Showing the ${shown} closest of the ${fmtInt(n_streaks)} passes that can leave a streak.`;
}

/** The forecast's figures and its table. What they mean, and the daylight, stand in the line above
    (skyLine). Exported for its unit test. */
export function PassesResult({ data }: { data: PassesResponse }) {
  if (!data.target_visible) {
    const { target_max_alt_deg: top, site } = data;
    const low = top < 0 ? "stays below the horizon" : `gets no higher than ${top}°`;
    return (
      <EmptyState
        title="Target below the observability horizon"
        message={`This target ${low} at ${site.name} during the window. The forecast counts passes only while it is above ${data.min_alt_deg}°.`}
      />
    );
  }
  const says = data.n_streaks !== undefined;
  const possible = (p: SatPass) => (p.sunlit && p.dark ? 0 : 1);
  const rows = says ? [...data.passes].sort((a, b) => possible(a) - possible(b)) : data.passes;
  return (
    <>
      <div className="ts-summary">
        {says ? (
          <div className="ts-summary__stat">
            <span className="ts-summary__v is-signal num">{fmtInt(data.n_streaks)}</span>
            <span className="ts-summary__k">can leave a streak</span>
          </div>
        ) : null}
        <div className="ts-summary__stat">
          <span className={says ? "ts-summary__v num" : "ts-summary__v is-signal num"}>
            {fmtInt(data.n_found)}
          </span>
          <span className="ts-summary__k">satellites within {data.sep_deg}°</span>
        </div>
        <div className="ts-summary__stat">
          <span className="ts-summary__v num">{data.target_max_alt_deg}°</span>
          <span className="ts-summary__k">highest in this window</span>
        </div>
        <div className="ts-summary__stat">
          <span className="ts-summary__v num">{fmtInt(data.n_considered)}</span>
          <span className="ts-summary__k">LEO objects propagated</span>
        </div>
        <div className="ts-summary__stat">
          <span className="ts-summary__v num">{data.window.window_min}m</span>
          <span className="ts-summary__k">window</span>
        </div>
        <div className="ts-summary__stat">
          <span className="ts-summary__v num">{Math.round(data.elapsed_ms)}ms</span>
          <span className="ts-summary__k">compute</span>
        </div>
      </div>

      {data.n_found === 0 ? (
        <EmptyState
          title="No satellites crossed the line of sight"
          message="Nothing within the threshold while the target was up. Widen the threshold or window, or try a different time."
        />
      ) : (
        <>
          <div className="ts-tally">
            <span className="label">All {fmtInt(data.n_found)} by operator</span>
            {data.operator_tally.slice(0, 8).map((o) => (
              <span key={o.operator} className="ts-tally__chip">
                {o.operator} <span className="num">{o.count}</span>
              </span>
            ))}
          </div>
          <DataTable columns={says ? LIT_COLUMNS : PASS_COLUMNS} rows={rows} rowKey={(r) => r.norad} />
          {data.truncated ? <p className="hint">{cappedNote(data)}</p> : null}
        </>
      )}
    </>
  );
}
