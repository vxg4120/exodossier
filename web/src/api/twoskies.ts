/* =============================================================================
   Follow-up bridge API. The view calls the ExoDossier FastAPI service under /api/twoskies
   (same-origin in the built SPA, dev-proxied to :8700). Kept separate from the main client so the
   shared client/types stay untouched. In mock mode (VITE_API_MOCK=1) the answers come from
   fixtures/twoskies.json: the target list and the congestion field are shaped like the live ones,
   and /passes is one canned Kitt Peak forecast moved into the window asked for, because the
   forecaster SGP4-propagates the satellite catalog server-side and the mock cannot. Whether the
   target is up and the sky is dark is worked out for the query, so the page's every state shows.
   ============================================================================= */

import { altitude, DARK_SUN_ALT_DEG, MIN_ALT_DEG, sunAltitude } from "../lib/sky";
import { delay, fetchJson, MOCK } from "./client";
import twoskiesFixture from "./fixtures/twoskies.json";

const BASE = "/api/twoskies";

export interface TwoSkyTarget {
  candidate_id: number | null;
  preferred_id?: string | null;
  candidate: string;
  host: string;
  tic_id: string | null;
  ra_deg: number;
  dec_deg: number;
  disposition: string;
  has_conflict: boolean;
  n_candidates: number;
  category: "famous" | "conflict" | "custom";
}

export interface TargetsResponse {
  targets: TwoSkyTarget[];
  n_famous: number;
  n_conflict: number;
  note: string;
}

export interface CongestionBin {
  alt_bin_km: number;
  inc_bin_deg: number;
  object_count: number;
}

export interface CongestionAstronomy {
  catalog_objects: number;
  tracked_with_elements: number;
  leo_objects: number;
  payloads_launched_1y: number;
  payloads_launched_30d: number;
  top_operators: { operator: string; payloads: number }[];
  shells: { alt_lo_km: number; alt_hi_km: number; objects: number }[];
  peak_bin: CongestionBin;
  bins: CongestionBin[];
  caveats: string[];
  note: string;
}

export interface SatPass {
  norad: number;
  name: string;
  operator: string | null;
  alt_km: number;
  closest_sep_deg: number;
  alt_deg: number;
  time_utc: string;
  /** Outside the Earth's shadow at its closest approach (absent from an API older than the page,
      like every optional field below). */
  sunlit?: boolean;
  /** The Sun is more than 12 degrees below the site's horizon at that moment. */
  dark?: boolean;
}

export interface PassesResponse {
  target: { ra_deg: number; dec_deg: number };
  site: { key: string | null; name: string; lat_deg: number; lon_deg: number; elev_km: number };
  window: { start_utc: string; end_utc: string; window_min: number; step_sec: number; steps: number };
  sep_deg: number;
  min_alt_deg: number;
  target_visible: boolean;
  target_max_alt_deg: number;
  /** The Sun's height at the site, below the horizon when negative. */
  sun_alt_deg?: { start: number; middle: number; end: number };
  /** Dark for the whole window; `dark_parts` says when, and is empty when it never is. */
  dark?: boolean;
  dark_parts?: { start_utc: string; end_utc: string }[];
  n_considered: number;
  n_found: number;
  n_sunlit?: number;
  /** Sunlit while the sky is dark: what can leave a streak. */
  n_streaks?: number;
  truncated: boolean;
  passes: SatPass[];
  operator_tally: { operator: string; count: number }[];
  elapsed_ms: number;
  caveats: string[];
}

export interface SiteOption {
  key: string;
  name: string;
  /** What a sentence calls it. */
  place: string;
  lat: number;
  lon: number;
}

/** The observatory presets mirror api/routers/twoskies.SITES (real ground-based follow-up sites).
    The positions are here too, because the form works out each site's night before it asks. */
export const SITES: SiteOption[] = [
  { key: "kitt_peak", name: "Kitt Peak, Arizona (TFOP)", place: "Kitt Peak", lat: 31.9583, lon: -111.5967 },
  { key: "paranal", name: "Cerro Paranal / VLT, Chile", place: "Cerro Paranal", lat: -24.6275, lon: -70.4044 },
  { key: "mauna_kea", name: "Maunakea, Hawaii", place: "Maunakea", lat: 19.8207, lon: -155.4681 },
  { key: "la_palma", name: "Roque de los Muchachos, La Palma", place: "La Palma", lat: 28.7606, lon: -17.8814 },
  { key: "siding_spring", name: "Siding Spring, Australia (TFOP)", place: "Siding Spring", lat: -31.2733, lon: 149.0644 },
  { key: "sutherland", name: "SAAO Sutherland, South Africa", place: "Sutherland", lat: -32.379, lon: 20.811 },
  { key: "generic_north", name: "Generic mid-northern site (35N)", place: "35° N", lat: 35.0, lon: 0.0 },
];

async function get<T>(path: string, params?: Record<string, string | number>): Promise<T> {
  const qs = params
    ? "?" + new URLSearchParams(Object.entries(params).map(([k, v]) => [k, String(v)])).toString()
    : "";
  return fetchJson<T>(`${BASE}${path}${qs}`, `/twoskies${path}`);
}

const fixture = twoskiesFixture as unknown as {
  targets: TargetsResponse;
  congestion: CongestionAstronomy;
  passes: PassesResponse;
};

export function getTargets(): Promise<TargetsResponse> {
  if (MOCK) return delay(fixture.targets);
  return get<TargetsResponse>("/targets");
}

export function getCongestionAstronomy(): Promise<CongestionAstronomy> {
  if (MOCK) return delay(fixture.congestion);
  return get<CongestionAstronomy>("/congestion-astronomy");
}

export interface PassQuery {
  ra: number;
  dec: number;
  datetime?: string;
  site?: string;
  window_min?: number;
  sep_deg?: number;
  min_alt_deg?: number;
}

/** The canned forecast as the answer to a query. Its passes keep their place in the window, their
    distances and the Earth's shadow; the target's height and the Sun's are the query's own, and
    a pass outside the window, the threshold or the target's time up is left out. */
export function cannedForecast(q: PassQuery): PassesResponse {
  const canned = fixture.passes;
  const site = SITES.find((s) => s.key === q.site) ?? SITES[0];
  const target = { ra_deg: q.ra, dec_deg: q.dec };
  const start = q.datetime ? Date.parse(q.datetime) : Date.now();
  const minutes = q.window_min ?? 60;
  const sep_deg = q.sep_deg ?? 5;
  const min_alt_deg = q.min_alt_deg ?? MIN_ALT_DEG;
  const iso = (ms: number) => new Date(ms).toISOString().replace(/\.\d+Z$/, "Z");
  const tenth = (deg: number) => Math.round(deg * 10) / 10;
  const isDark = (ms: number) => sunAltitude(site, ms) < DARK_SUN_ALT_DEG;
  const each = Array.from({ length: minutes + 1 }, (_, i) => start + i * 60_000);
  const heights = each.map((ms) => altitude(target, site, ms));
  const dark = each.filter(isDark);
  const shift = start - Date.parse(canned.window.start_utc);
  const passes = canned.passes
    .map((p) => ({ ...p, at: Date.parse(p.time_utc) + shift }))
    .filter(
      (p) =>
        p.at <= each[minutes] &&
        p.closest_sep_deg < sep_deg &&
        altitude(target, site, p.at) >= min_alt_deg,
    )
    // every satellite over a site that is not dark yet is still in sunlight itself
    .map(({ at, ...p }) => ({
      ...p,
      time_utc: iso(at),
      sunlit: p.sunlit || !isDark(at),
      dark: isDark(at),
    }));
  const tally = new Map<string, number>();
  for (const p of passes) {
    const operator = p.operator ?? "Unattributed";
    tally.set(operator, (tally.get(operator) ?? 0) + 1);
  }
  return {
    ...canned,
    target,
    site: { ...canned.site, key: site.key, name: site.name, lat_deg: site.lat, lon_deg: site.lon },
    window: {
      ...canned.window,
      start_utc: iso(start),
      end_utc: iso(each[minutes]),
      window_min: minutes,
      steps: Math.ceil((minutes * 60) / canned.window.step_sec) + 1,
    },
    sep_deg,
    min_alt_deg,
    target_visible: heights.some((h) => h >= min_alt_deg),
    target_max_alt_deg: tenth(Math.max(...heights)),
    sun_alt_deg: {
      start: tenth(sunAltitude(site, start)),
      middle: tenth(sunAltitude(site, start + minutes * 30_000)),
      end: tenth(sunAltitude(site, each[minutes])),
    },
    dark: dark.length === each.length,
    dark_parts: dark.length
      ? [{ start_utc: iso(dark[0]), end_utc: iso(dark[dark.length - 1]) }]
      : [],
    n_found: passes.length,
    n_sunlit: passes.filter((p) => p.sunlit).length,
    n_streaks: passes.filter((p) => p.sunlit && p.dark).length,
    passes,
    operator_tally: [...tally]
      .map(([operator, count]) => ({ operator, count }))
      .sort((a, b) => b.count - a.count),
  };
}

export function getPasses(q: PassQuery): Promise<PassesResponse> {
  if (MOCK) return delay(cannedForecast(q));
  const params: Record<string, string | number> = { ra: q.ra, dec: q.dec };
  if (q.datetime) params.datetime = q.datetime;
  if (q.site) params.site = q.site;
  if (q.window_min !== undefined) params.window_min = q.window_min;
  if (q.sep_deg !== undefined) params.sep_deg = q.sep_deg;
  if (q.min_alt_deg !== undefined) params.min_alt_deg = q.min_alt_deg;
  return get<PassesResponse>("/passes", params);
}
