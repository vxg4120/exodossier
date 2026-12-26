/* =============================================================================
   API client. Real mode: fetch JSON from the FastAPI service under /api (dev-proxied to :8700, or
   same-origin when the SPA is served from web/dist). Mock mode (VITE_API_MOCK=1): resolve every
   request from the JSON fixtures in ./fixtures — no network — so the catalog is fully explorable
   before the API is up. The mock router mirrors the API's query semantics (substring search,
   limit/offset pagination + total, id/name lookup) so views exercise the same code paths.
   ============================================================================= */

import type {
  Attribution,
  ConflictFilters,
  ConflictsResponse,
  ConflictType,
  FamousPlanetsResponse,
  LatestPapers,
  LightcurveCohort,
  LightcurveResults,
  LightcurveSummary,
  RomanExposures,
  RomanField,
  RomanKind,
  RomanSummary,
  RomanTargets,
  SearchResponse,
  SearchResult,
  Stats,
  Stories,
  TargetDetail,
} from "./types";

import statsFixture from "./fixtures/stats.json";
import searchFixture from "./fixtures/search.json";
import targetsFixture from "./fixtures/targets.json";
import conflictsDisposition from "./fixtures/conflicts_disposition.json";
import conflictsRadius from "./fixtures/conflicts_radius.json";
import conflictsPeriod from "./fixtures/conflicts_period.json";
import conflictsTeff from "./fixtures/conflicts_teff.json";
import attributionFixture from "./fixtures/attribution.json";
import storiesFixture from "./fixtures/stories.json";
import lightcurvesFixture from "./fixtures/lightcurves.json";
import famousFixture from "./fixtures/famous.json";
import papersFixture from "./fixtures/papers.json";
import romanFixture from "./fixtures/roman.json";
import romanSkyFixture from "./fixtures/roman_sky.json";

import { whileHere } from "../lib/leaving";

export const MOCK = import.meta.env.VITE_API_MOCK === "1";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/* ---- real transport ------------------------------------------------------- */
/** Upper bound on any GET, as on orbital. A request the API never answers (a cold cache warming
    an aggregate, a dropped connection) would otherwise leave the view on its loading state with
    no way out; past this the caller's Async state shows the error with a Retry control. */
export const REQUEST_TIMEOUT_MS = 30_000;

declare global {
  interface Window {
    /** What the page has asked for before any script of the app was there, by address. */
    firstData?: Record<string, Promise<Response>>;
  }
}

/** How long after the start of the visit an answer to that is still taken, in milliseconds. */
const FIRST_DATA_MS = 60_000;

/** fetch, or the answer to the same request if the page has sent it ahead (api/first_paint.py). An
    answer is good for one time: whoever asks again wants to know what holds now. */
function ask(url: string, init: RequestInit): Promise<Response> {
  const sent = typeof window === "undefined" ? undefined : window.firstData?.[url];
  if (!sent) return fetch(url, init);
  delete window.firstData![url];
  if (performance.now() > FIRST_DATA_MS) return fetch(url, init);
  // lost on the way, as on a phone between two cells: as if it had never been sent
  return sent.catch(() => fetch(url, init));
}

/** fetch with the timeout, the JSON accept header and a readable failure for every outcome:
    a non-2xx status, a timeout, and a body that is not JSON (a proxy's HTML error page served
    with a 200) each name the path they failed on. */
export const fetchJson = <T,>(url: string, path: string): Promise<T> =>
  whileHere(
    () => fetchOnce<T>(url, path),
    (error) => error instanceof ApiError && error.status >= 400,
  );

async function fetchOnce<T>(url: string, path: string): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  // the signal ends a request of this one's own, but not one that the page has sent ahead
  const inTime = <R,>(answer: Promise<R>): Promise<R> =>
    Promise.race([
      answer,
      new Promise<never>((_, reject) =>
        controller.signal.addEventListener("abort", () => reject(controller.signal.reason)),
      ),
    ]);
  try {
    const res = await inTime(
      ask(url, { headers: { accept: "application/json" }, signal: controller.signal }),
    );
    if (!res.ok) {
      let detail = `${res.status} ${res.statusText} for ${path}`;
      try {
        const j = (await inTime(res.json())) as { detail?: string };
        if (typeof j?.detail === "string") detail = `${res.status} ${j.detail} for ${path}`;
      } catch {
        /* non-JSON error body: keep the status line */
      }
      throw new ApiError(detail, res.status);
    }
    try {
      return (await inTime(res.json())) as T;
    } catch {
      throw new ApiError(`Not JSON from the API for ${path}`, res.status);
    }
  } catch (err) {
    // whatever ailed the API then, the other answers from that moment say nothing of what holds when
    // somebody presses Retry
    delete window.firstData;
    if (controller.signal.aborted) {
      throw new ApiError(
        `No answer from the API within ${REQUEST_TIMEOUT_MS / 1000}s for ${path}`,
        0,
      );
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

async function realGet<T>(path: string, params: Record<string, string | number> = {}): Promise<T> {
  const wants = new URLSearchParams(Object.entries(params).map(([k, v]) => [k, String(v)])).toString();
  // no lone "?": what the page has asked for ahead is found by its address
  return fetchJson<T>(`/api${path}${wants && `?${wants}`}`, path);
}

/* ---- mock transport ------------------------------------------------------- */
const MOCK_LATENCY_MS = 130;
export const delay = <T>(value: T): Promise<T> =>
  new Promise((resolve) => setTimeout(() => resolve(value), MOCK_LATENCY_MS));

const searchPool: SearchResult[] = searchFixture.results;
const targetData = targetsFixture as unknown as {
  targets: Record<string, TargetDetail>;
  aliases: Record<string, number>;
};
const conflictFixtures: Record<ConflictType, ConflictsResponse> = {
  disposition: conflictsDisposition as ConflictsResponse,
  radius: conflictsRadius as ConflictsResponse,
  period: conflictsPeriod as ConflictsResponse,
  teff: conflictsTeff as ConflictsResponse,
};

/* The spellings that the fixtures can tell apart. api/spellings.py knows more of them: Greek
   letters, constellations, TOI and KOI numbers, the names of famous planets. */

/** "TIC 278892590" / "TIC278892590" -> "278892590": a star's number is stored without the name of
    its catalog. "Gaia-4 b" is a planet and keeps its first word. */
function stripCatalogPrefix(q: string): string {
  return q.trim().replace(/^(?:(?:tic|kic|epic)[\s-]*(?=\d)|gaia[\s-]*(?:dr\d[\s-]*)?(?=\d{6}))/i, "");
}

/** A name without case, blanks and hyphens: "Kepler-452b" and "Kepler-452 b" are the same. */
function squash(name: string): string {
  return name.toLowerCase().replace(/[ -]/g, "");
}

/** What the text names exactly comes first, a planet before its star, then the names that begin
    with it, then those that contain it. */
function mockSearch(q: string): SearchResponse {
  const key = squash(stripCatalogPrefix(q));
  const rank = (r: SearchResult) => {
    const names = [r.target, r.host, r.tic_id ?? ""].map(squash);
    if (names.includes(key)) return names[0] === key ? 0 : 1;
    if (names.some((n) => n.startsWith(key))) return 2;
    return names.some((n) => n.includes(key)) ? 3 : 4;
  };
  const hits = key
    ? searchPool
        .filter((r) => rank(r) < 4)
        .sort((a, b) => rank(a) - rank(b) || a.target.localeCompare(b.target))
        .slice(0, 50)
    : [];
  return { query: q, count: hits.length, results: hits };
}

/** A row number, bare as it is; then a name in any case and spacing; then a star's TIC number. */
function mockTarget(id: string): TargetDetail {
  const { targets, aliases } = targetData;
  const named = Object.keys(aliases).find((name) => squash(name) === squash(id));
  const found =
    targets[id] ??
    (named
      ? targets[String(aliases[named])]
      : Object.values(targets).find((t) => t.star.tic_id === stripCatalogPrefix(id)));
  if (!found) throw new ApiError(`404 No target resolves for ${id}`, 404);
  return found;
}

/** A name as the API's filter compares it: without case, blanks and hyphens. */
const bare = (name: string) => name.toLowerCase().replace(/[\s\u2010-\u2015\u2212-]+/g, "");

function mockConflicts(
  type: ConflictType,
  limit: number,
  offset: number,
  { q = "", dramatic = false, minSigma = 0 }: ConflictFilters,
): ConflictsResponse {
  const f = conflictFixtures[type];
  const typed = bare(q);
  // as the API matches: a name anywhere in it, a catalog number from its beginning
  const rows = f.rows.flatMap((r) => {
    if (dramatic && !r.dramatic) return [];
    if (minSigma && (r.tension?.sigma ?? 0) < minSigma) return [];
    if ([r.target, r.host].some((name) => bare(name).includes(typed))) return [r];
    const byTic = r.tic_id && [r.tic_id, `tic${r.tic_id}`].some((id) => id.startsWith(typed));
    return byTic ? [{ ...r, found_as: `TIC ${r.tic_id}` }] : [];
  });
  // The fixture keeps the real corpus's total (thousands) but ships one page of rows, so the
  // pager would offer pages the mock cannot fill and land on "Nothing on this page", a state
  // that means the list shrank. The totals here count the rows the mock can serve, as the
  // light-curve mock already does; the tab badges still show the snapshot's counts.
  return {
    ...f,
    rows: rows.slice(offset, offset + limit),
    total: rows.length,
    unfiltered_total: f.rows.length,
    limit,
    offset,
  };
}

/* ---- public API ----------------------------------------------------------- */
// The topbar telemetry and the Overview both ask for the stats on the same first render; the
// second caller joins the first caller's in-flight request instead of opening a second one. The
// promise is dropped once it settles, so a later mount or a reload still fetches fresh numbers.
let statsInFlight: Promise<Stats> | null = null;

export function getStats(): Promise<Stats> {
  if (!statsInFlight) {
    const request = MOCK ? delay(statsFixture as Stats) : realGet<Stats>("/stats");
    statsInFlight = request.finally(() => {
      statsInFlight = null;
    });
  }
  return statsInFlight;
}

export function searchTargets(q: string): Promise<SearchResponse> {
  if (MOCK) return delay(mockSearch(q));
  return realGet<SearchResponse>("/search", { q });
}

export function getTarget(id: string): Promise<TargetDetail> {
  if (MOCK) {
    try {
      return delay(mockTarget(id));
    } catch (e) {
      return Promise.reject(e);
    }
  }
  return realGet<TargetDetail>(`/target/${encodeURIComponent(id)}`);
}

/** The query of a conflict list: which one, and the filters that are set. */
function conflictParams(type: ConflictType, { q, dramatic, minSigma }: ConflictFilters) {
  const params: Record<string, string> = { type };
  if (q?.trim()) params.q = q.trim();
  // the API refuses each of them on a list that has no such thing
  if (dramatic && type === "disposition") params.dramatic = "true";
  if (minSigma && type !== "disposition") params.min_sigma = String(minSigma);
  return params;
}

export function getConflicts(
  type: ConflictType,
  limit: number,
  offset: number,
  filters: ConflictFilters = {},
): Promise<ConflictsResponse> {
  if (MOCK) return delay(mockConflicts(type, limit, offset, filters));
  return realGet<ConflictsResponse>("/conflicts", { ...conflictParams(type, filters), limit, offset });
}

/** Every row of a conflict list as a CSV file. The API makes it, so offline there is none. */
export function conflictsCsvUrl(type: ConflictType, filters: ConflictFilters): string | null {
  return MOCK ? null : `/api/conflicts.csv?${new URLSearchParams(conflictParams(type, filters))}`;
}

export function getAttribution(): Promise<Attribution> {
  if (MOCK) return delay(attributionFixture as Attribution);
  return realGet<Attribution>("/attribution");
}

/* Mock mode replays a small pipeline output (fixtures/lightcurves.json: twenty graded TOIs across
   the three cohorts, generated from the mock target map so every row's link resolves), paged and
   filtered the way the API does it. */
const lightcurveData = lightcurvesFixture as unknown as {
  summary: LightcurveSummary;
  rows: LightcurveResults["rows"];
};

export function getLightcurveSummary(): Promise<LightcurveSummary> {
  if (MOCK) return delay(lightcurveData.summary);
  return realGet<LightcurveSummary>("/lightcurves/summary");
}

export function getLightcurveResults(
  limit: number,
  offset: number,
  cohort: LightcurveCohort | null,
): Promise<LightcurveResults> {
  if (MOCK) {
    const all = cohort
      ? lightcurveData.rows.filter((r) => r.cohort === cohort)
      : lightcurveData.rows;
    return delay({
      rows: all.slice(offset, offset + limit),
      total: all.length,
      limit,
      offset,
      sort: "cohort",
      cohort,
    });
  }
  const params: Record<string, string | number> = { limit, offset };
  if (cohort) params.cohort = cohort;
  return realGet<LightcurveResults>("/lightcurves/results", params);
}

export function getStories(): Promise<Stories> {
  if (MOCK) return delay(storiesFixture as Stories);
  return realGet<Stories>("/stories");
}

export function getPapers(): Promise<LatestPapers> {
  if (MOCK) return delay(papersFixture as LatestPapers);
  return realGet<LatestPapers>("/papers");
}

/** The same for a feed reader. The API writes it, so offline there is none. */
export const PAPERS_FEED = MOCK ? null : "/papers.xml";

/* The famous-planets list lives in api/famous.py; the SPA only renders what the API resolved.
   The fixture is a few of the mock targets, its figures taken from their claims in targets.json. */
export function getFamousPlanets(): Promise<FamousPlanetsResponse> {
  if (MOCK) return delay(famousFixture as unknown as FamousPlanetsResponse);
  return realGet<FamousPlanetsResponse>("/planets/famous");
}

/* ---- the Roman Space Telescope (api/roman.py) ---- */
/* The mock replays a slice of a real pull: the summary as it was, a thinned sky map, one page of
   the list per kind, and the newest files of the most-imaged star (fixtures/roman*.json). As with
   the conflicts, a total counts the rows the mock can serve. */
const romanData = romanFixture as unknown as {
  summary: RomanSummary;
  targets: Record<RomanKind, RomanTargets["rows"]>;
  exposures: Omit<RomanExposures, "total" | "limit" | "offset">;
};

export function getRoman(): Promise<RomanSummary> {
  if (MOCK) return delay(romanData.summary);
  return realGet<RomanSummary>("/roman");
}

export function getRomanSky(): Promise<{ fields: RomanField[] }> {
  if (MOCK) return delay(romanSkyFixture as unknown as { fields: RomanField[] });
  return realGet<{ fields: RomanField[] }>("/roman/sky");
}

export function getRomanTargets(
  kind: RomanKind,
  limit: number,
  offset: number,
): Promise<RomanTargets> {
  if (MOCK) {
    const rows = romanData.targets[kind];
    return delay({ kind, rows: rows.slice(offset, offset + limit), total: rows.length, limit, offset });
  }
  return realGet<RomanTargets>("/roman/targets", { kind, limit, offset });
}

export function getTargetRoman(id: string, limit: number, offset: number): Promise<RomanExposures> {
  if (MOCK) {
    const { rows, ...head } = romanData.exposures;
    return delay({ ...head, rows: rows.slice(offset, offset + limit), total: rows.length, limit, offset });
  }
  return realGet<RomanExposures>(`/target/${encodeURIComponent(id)}/roman`, { limit, offset });
}
