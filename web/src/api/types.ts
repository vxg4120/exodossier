/* Response types — mirror api/queries.py exactly. */

export interface IngestRun {
  source: string;
  endpoint: string;
  status: string | null;
  rows_ingested: number | null;
  bytes_downloaded: number | null;
  finished_at: string | null;
  /** The last pull that actually landed rows (a skipped_fresh check leaves these untouched). */
  last_ok_at: string | null;
  last_ok_rows: number | null;
}

export interface Stats {
  stars: number;
  candidates: number;
  identifiers: number;
  source_assertions: number;
  merge_events: number;
  conflicts: {
    disposition: number;
    disposition_dramatic: number;
    radius: number;
    /** optional while an API from before this list can still answer */
    period?: number;
    teff: number;
  };
  ingest_runs: IngestRun[];
}

export interface SearchResult {
  candidate_id: number;
  /** The planet's own name or number, which outlives the nightly renumbering of candidate_id.
      Link with it, through planetPath. An older API leaves it out. */
  preferred_id?: string | null;
  target: string;
  host: string;
  tic_id: string | null;
  disposition: string | null;
  /** The name or number that was found, when the row shows it nowhere else: Poltergeist for
      PSR B1257+12 c. An older API leaves it out. */
  found_as?: string | null;
  /** Whether that is a name of the star: Pollux is not what its planet is called. */
  found_as_host?: boolean;
}

export interface SearchResponse {
  query: string;
  count: number;
  results: SearchResult[];
}

export interface Identifier {
  id_type: string;
  id_value: string;
  source: string;
  confidence: number | null;
  owner: "candidate" | "star";
}

/** What a number is when its source did not simply measure it (api/queries.py): a mass-radius
    relation's estimate, one end of a range, or a mass known only as a minimum. */
export type Qualifier = "calculated" | "upper_limit" | "lower_limit" | "msini";

export interface Assertion {
  source: string;
  value: string;
  canonical_disposition: string | null;
  source_ref: string | null;
  /** Where the citation leads: an https address on a host NASA's references use (_ref_url in
      api/queries.py), else null. Optional so an older API or fixture still renders. */
  source_url?: string | null;
  observed_at: string | null;
  /** null for a plain value. Optional so an older API or fixture still renders. */
  qualifier?: Qualifier | null;
  /** null for a claim that counts when the site looks for disagreements. Optional likewise. */
  set_aside?: SetAside | null;
  /** how much larger and how much smaller the value can be, by its source; null where it gives no
      margin. Optional likewise. */
  err_plus?: number | null;
  err_minus?: number | null;
}

/** Of the values that disagree, the two that their margins explain least (identity/disagree.py). */
export interface Tension {
  /** how many times the margin between them they are apart */
  sigma: number;
  low: TensionEnd;
  high: TensionEnd;
}
interface TensionEnd {
  value: number;
  err_plus: number | null;
  err_minus: number | null;
  /** the paper, or the source when it cites none */
  by: string;
}

/** Why a claim is shown and does not count (identity/disagree.py holds the rule): NASA's label for
    one set of values, a KOI table NASA has replaced, the Sun's temperature that the TESS lists fill
    in for a star they have none for, a planet radius larger than the Sun's. */
export type SetAside =
  | "solution_label"
  | "community_report"
  | "superseded_table"
  | "tess_default"
  | "larger_than_sun";

export interface AttributeGroup {
  attribute: string;
  level: "candidate" | "star";
  unit: string | null;
  kind: "numeric" | "disposition";
  conflict: boolean;
  resolved: string | number | null;
  /** What the resolved number is, when it is not a plain value (see Qualifier). */
  resolved_qualifier?: Qualifier | null;
  /** null for a group without a conflict, and for one whose values have no margins. */
  tension?: Tension | null;
  assertions: Assertion[];
}

export interface Sibling {
  candidate_id: number;
  preferred_id?: string | null;
  name: string;
  disposition: string | null;
}

/** How the NASA Exoplanet Archive credits a planet's discovery; any part can be missing. */
export interface Discovery {
  method: string | null;
  year: number | null;
  facility: string | null;
}

/** A candidate on another star within 2 arcseconds with the same period: one dip, listed twice. */
export interface SameSignal {
  candidate_id: number;
  preferred_id?: string | null;
  name: string;
  tic_id: string | null;
  disposition: string | null;
  period_days: number;
  sep_arcsec: number;
}

/** Public Roman exposures whose detectors the star falls on (identity/roman.py). */
export interface RomanCoverage {
  n_exposures: number;
  first_at: string;
  last_at: string;
  exposure_s: number | null;
  filters: string[];
  programs: { program: number; title: string | null }[];
}

/* The fields marked optional arrived later than the page: served against an older API (or an older
   fixture) it leaves their rows out. */
export interface TargetDetail {
  /** What the papers of the last weeks changed about it; null when that is nothing, and left out by
      an API from before them. */
  new_papers?: LatestPapers | null;
  candidate: {
    candidate_id: number;
    preferred_id?: string | null;
    name: string;
    disposition: string | null;
    period_days: number | null;
    planet_radius_re: number | null;
    planet_mass_me?: number | null;
    semi_major_axis_au?: number | null;
    /** attribute code -> what its number is, for the attributes that are not plain values */
    qualifiers?: Record<string, Qualifier>;
  };
  star: {
    star_id: number;
    name: string;
    tic_id: string | null;
    ra_deg: number | null;
    dec_deg: number | null;
    teff_k: number | null;
    logg: number | null;
    rstar_rsun: number | null;
    mstar_msun?: number | null;
    distance_pc?: number | null;
    qualifiers?: Record<string, Qualifier>;
  };
  discovery?: Discovery | null;
  roman?: RomanCoverage | null;
  identifiers: Identifier[];
  attributes: AttributeGroup[];
  conflict_attributes: string[];
  /** true when only the KOI table calls it a planet and NASA's planet tables do not list it. */
  not_in_planet_tables?: boolean;
  sibling_candidates: Sibling[];
  same_signal?: SameSignal[];
}

export type ConflictType = "disposition" | "radius" | "period" | "teff";

export interface BySourceDisposition {
  source: string;
  disposition: string | null;
}
export interface BySourceRange {
  source: string;
  min: number | null;
  max: number | null;
  n: number;
}

export interface ConflictRow {
  candidate_id: number;
  preferred_id?: string | null;
  target: string;
  host: string;
  tic_id: string | null;
  attribute: string;
  resolved: string | number | null;
  unit?: string | null;
  // disposition rows
  dispositions?: string[];
  dramatic?: boolean;
  // numeric rows
  /** the value the dossier leads with, and what kind of number it is when it is no plain value: a
      limit can lie outside min to max, which is the range of what the sources measured */
  resolved_value?: number | null;
  resolved_qualifier?: Qualifier | null;
  min?: number | null;
  max?: number | null;
  spread_pct?: number;
  /** null when no two of the values that disagree have margins */
  tension?: Tension | null;
  /** how many of the shortest period the longest is, when every source gives a whole number of it */
  times?: number | null;
  n_sources?: number;
  /** the name or number the filter found the row by, when the row does not show it */
  found_as?: string | null;
  by_source: (BySourceDisposition | BySourceRange)[];
}

/** What narrows a conflict list. */
export interface ConflictFilters {
  /** part of a planet's or a host's name, or the beginning of a catalog number */
  q?: string;
  /** only a false positive against a confirmed or known planet (the disposition list) */
  dramatic?: boolean;
  /** only a tension of at least this many sigma (the lists of numbers) */
  minSigma?: number;
}

export interface ConflictsResponse {
  type: ConflictType;
  rows: ConflictRow[];
  /** the rows that the filters keep */
  total: number;
  /** The whole list. An API from before the filters leaves it out, and has not applied them. */
  unfiltered_total?: number;
  /** the day the graph was built */
  as_of?: string | null;
  limit: number;
  offset: number;
}

export interface AttributionSource {
  name: string;
  operator: string;
  used_for: string;
  url: string;
  citation: string;
}
export interface Attribution {
  summary: string;
  sources: AttributionSource[];
  notes: string;
}

/* ---- light-curve pipeline (/api/lightcurves) ------------------------------ */
export type LightcurveCohort = "gold_planet" | "gold_fp" | "discovery";

export interface LightcurveDetection {
  method: string;
  period_days: number | null;
  depth_ppm: number | null;
  duration_hr: number | null;
  snr: number | null;
  sde: number | null;
}

export interface LightcurveCohortSummary {
  label: string;
  description: string;
  targets: number;
  processed: number;
  by_verdict: Record<string, number>;
}

export interface LightcurveSummary {
  state: "ready" | "empty";
  targets: number;
  processed: number;
  not_processed: number;
  pending: number;
  gold_planets: { targets: number; recovered: number; recovered_exact: number };
  gold_false_positives: { targets: number; with_signal: number };
  discovery: { targets: number; with_signal: number };
  by_cohort: Record<LightcurveCohort, LightcurveCohortSummary>;
  last_run_at: string | null;
  data_vintage: string | null;
  run_attempts: number;
  median_runtime_s: number | null;
  lightcurve_files: number;
  lightcurve_stars: number;
  last_fetch_at: string | null;
  rules: { period_tolerance: number; snr_min: number; statement: string };
  verdicts: Record<string, string>;
}

export interface LightcurveRow {
  target_id: number;
  /** The candidate this TOI resolves to in the current graph; null when it no longer resolves. */
  candidate_id: number | null;
  preferred_id?: string | null;
  name: string;
  host: string | null;
  tic_id: string;
  toi: string | null;
  cohort: LightcurveCohort;
  stratum: string | null;
  /** The TFOPWG disposition the slice was chosen and graded against (ExoFOP's TOI list of
      2026-07-15 for the current slice); it never changes after selection. */
  tfopwg_disp: string | null;
  /** The disposition ExoFOP's TOI list gives today, from the graph; null when the graph has no
      exofop_toi claim for the TOI. Optional so an older API or fixture still renders. */
  tfopwg_disp_now?: string | null;
  canonical_disp: string | null;
  /** The TOI list's period; null when it is not known (ExoFOP writes 0 there, and an API from
      before 2026-12-22 sends that 0 on). */
  known_period_days: number | null;
  known_depth_ppm: number | null;
  tmag: number | null;
  run_status: string | null;
  n_sectors: number | null;
  baseline_days: number | null;
  runtime_s: number | null;
  data_vintage: string | null;
  finished_at: string | null;
  /** A key of LightcurveSummary.verdicts. */
  verdict: string;
  /** Found period over catalog period where the two match: 1, or a harmonic such as 0.5 or 2. */
  match: number | null;
  phase_offset: number | null;
  /** Why a planet was missed (with the neighbour planet found instead, by name) or why there is no
      result; null when there is nothing to explain. */
  reason: string | null;
  best: LightcurveDetection | null;
  single_event: LightcurveDetection | null;
}

export interface LightcurveResults {
  rows: LightcurveRow[];
  total: number;
  limit: number;
  offset: number;
  sort: string;
  cohort: LightcurveCohort | null;
}

/* ---- /api/stories: what changed across the retained raw snapshots ------------------------- */
/** A TFOPWG code (PC, APC, CP, KP, FP, FA), null for a TOI with no disposition yet, or one of
    the two sentinels for a TOI that was not on the list at one end of the comparison. */
export type TfopwgCode = string | null;

export interface ConfirmedPoint {
  date: string;
  count: number;
  /** vs the snapshot before; null on the first */
  added: number | null;
  removed: number | null;
}

export interface NewPlanet {
  pl_name: string;
  host: string | null;
  facility: string | null;
  radius_re: number | null;
  radius_qualifier?: Qualifier | null;
  period_days: number | null;
  period_qualifier?: Qualifier | null;
  first_seen: string;
  /** The day the NASA Exoplanet Archive released it as a confirmed planet. Null when that is not
      known; the planet then arrived after `last_absent`'s snapshot and by `first_seen`'s. */
  released?: string | null;
  last_absent?: string | null;
}

export interface PlanetRecord {
  pl_name: string;
  host: string | null;
  facility: string | null;
  value: number;
}

export interface VerdictTransition {
  from: TfopwgCode;
  to: TfopwgCode;
  count: number;
}

export interface VerdictWindow {
  from_date: string | null;
  to_date: string | null;
  transitions: VerdictTransition[];
}

/* ---- what the papers of the last weeks say (api/papers.py) ---- */
/** The numbers that are followed from one paper to the next. */
export type PaperAttribute = "planet_radius_re" | "planet_mass_me" | "period_days";

/** A number as a paper gives it, and how far off it can be. */
export interface PaperNumber {
  value: number;
  err_plus: number | null;
  err_minus: number | null;
  /** How many different ones the paper gives, and from where to where they go; null for one. */
  solutions: { n: number; low: number; high: number } | null;
}

export interface CitedPaper {
  paper: string | null;
  paper_url: string | null;
  /** The month it came out, "2026-07", or the year alone. */
  published: string;
}

/** One planet in one paper. */
export interface PaperRow extends CitedPaper {
  candidate_id: number;
  name: string;
  preferred_id: string | null;
  /** The day on which NASA's archive released the paper's numbers. */
  released: string;
  /** The archive has given them a new day since: they were there by `released`. */
  corrected: boolean;
  /** The newest day it gave them, when it has corrected them. */
  redated: string | null;
}

/** One number out of a paper. */
export interface NumberRow extends PaperRow, PaperNumber {
  attribute: PaperAttribute;
  qualifier: "msini" | null;
}

/** A number that no paper gave before. */
export interface FirstNumber extends NumberRow {
  /** For the first mass of a planet of which only the least it can be was known: that number. */
  minimum: (PaperNumber & CitedPaper) | null;
}

/** A number that is 1 % or more away from the one before. */
export interface ChangedNumber extends NumberRow {
  before: PaperNumber & CitedPaper;
  change_pct: number;
  /** How far apart the two are by their margins; null when one of them has none. */
  sigma: number | null;
}

/** A planet that no paper confirmed before. */
export interface AddedPlanet extends PaperRow {
  numbers: Partial<Record<PaperAttribute, PaperNumber & Pick<NumberRow, "qualifier">>>;
  /** The other papers of the same day that confirm it. */
  also?: CitedPaper[];
}

export interface LatestPapers {
  /** The newest day of release, and the first day of the lists; null before the first pull that
      asks for the days. */
  as_of: string | null;
  since: string | null;
  changed: ChangedNumber[];
  first: FirstNumber[];
  new: AddedPlanet[];
}

/** The same in a few lines, for the landing page. */
export interface PapersInShort {
  as_of: string | null;
  since: string | null;
  changed: number;
  changed_planets: number;
  /** How many of the changes the margins do not explain. */
  unexplained: number;
  first: number;
  new: number;
  /** The planets whose numbers moved the most, each by its largest step. */
  largest: ChangedNumber[];
}

export interface Stories {
  as_of: string | null;
  confirmed: {
    series: ConfirmedPoint[];
    baseline_date: string | null;
    added_since_baseline: number;
    removed_since_baseline: number;
    removed: { pl_name: string; last_seen: string }[];
    month_baseline_date: string | null;
    added_since_month: number;
    newest: NewPlanet[];
    /** How many more planets have the date of the last one in `newest`. */
    newest_more?: number;
    sizes: { bin: string; count: number }[];
    facilities: { facility: string; count: number }[];
    records: {
      smallest: PlanetRecord | null;
      shortest_period: PlanetRecord | null;
      longest_period: PlanetRecord | null;
    };
  };
  toi_verdicts: VerdictWindow & {
    demoted: { toi: string; tic_id: number | null; from: string; to: string }[];
  };
  toi_verdicts_month: VerdictWindow;
  toi_mix: { disposition: TfopwgCode; count: number }[];
  toi_alerts_monthly: { month: string; count: number; partial: boolean }[];
  papers?: PapersInShort;
}

/** An archive family with at least one claim about a planet (GET /api/planets/famous). */
export type ArchiveFamily = "NASA" | "ExoFOP" | "KOI";

/** One entry of the famous-planets list (api/famous.py), resolved against the graph. */
export interface FamousPlanet {
  /** Canonical name as the graph has it. */
  name: string;
  /** Common search spellings from the list ("Kepler-452b", "Proxima b"). */
  aliases: string[];
  /** The planet's preferred /target/... path, percent-encoded as the head's canonical is. */
  path: string;
  host: string | null;
  /** The representative disposition the dossier shows. */
  disposition: string | null;
  radius_re: number | null;
  /** What radius_re is, when it is not a plain value ("calculated": worked out from the mass). */
  radius_qualifier?: Qualifier | null;
  period_days: number | null;
  disc_facility: string | null;
  /** Families with any claim, in the order NASA, ExoFOP, KOI. */
  sources: ArchiveFamily[];
  /** Attribute codes the sources disagree on (the dossier's own conflict test). */
  conflicts: string[];
  /** Min and max of every plain radius claim, present only when there are 2+ distinct values. */
  radius_range: [number, number] | null;
}

export interface FamousPlanetsResponse {
  planets: FamousPlanet[];
  /** List names that did not resolve. Kept for the logs; the UI shows them nowhere. */
  missing: string[];
  /** The planets with a name of their own, by that name. An older API leaves it out. */
  named?: NamedPlanet[];
}

/** Dimidium is 51 Peg b, and its star, 51 Peg, is Helvetios. */
export interface NamedPlanet {
  name: string;
  planet: string;
  host: string;
  host_name: string | null;
  path: string;
}

/* ---- the Nancy Grace Roman Space Telescope (/api/roman; api/roman.py) ---------------------- */
export interface RomanProgram {
  program: number;
  title: string | null;
  stars: number;
  exposures: number;
  first_at: string;
  last_at: string;
}

export interface RomanMilestone {
  start: string;
  /** The last day of a season; null for a single date. */
  end: string | null;
  done: boolean;
  /** Planned for a day that has passed, and not yet checked here. */
  overdue: boolean;
  source: string;
  title: string;
}

export interface RomanSummary {
  launched: string;
  /** When MAST's list was last read; null before the first pull. */
  checked_at: string | null;
  exposures: { total: number; first_at: string | null; last_at: string | null };
  coverage: {
    stars: number;
    stars_imaged: number;
    hosts_imaged: number;
    planets: number;
    planets_imaged: number;
    microlensing: number;
    microlensing_imaged: number;
  };
  programs: RomanProgram[];
  /** Planets the NASA Exoplanet Archive credits to Roman. */
  discoveries: { name: string; method: string | null; year: number | null }[];
  milestones: RomanMilestone[];
  milestones_as_of: string;
  /** The spacecraft's own record on the sister site, which follows satellites. */
  spacecraft_url?: string;
}

/** [name, arcminutes east, arcminutes north, public Roman exposures] */
export type RomanSkyStar = [string, number, number, number];

export interface RomanField {
  key: string;
  title: string;
  /** The panel's centre in degrees and its half-width in arcminutes. */
  ra: number;
  dec: number;
  half: number;
  stars: RomanSkyStar[];
  imaged: number;
  /** Detector corners as x1, y1 ... x4, y4 in the panel's arcminutes. */
  outlines: number[][];
}

export type RomanKind = "planets" | "microlensing" | "candidates" | "all";

export interface RomanTarget {
  host: string;
  n_exposures: number;
  first_at: string;
  last_at: string;
  exposure_s: number | null;
  filters: string[];
  n_programs: number;
  candidates: {
    candidate_id: number;
    preferred_id?: string | null;
    name: string;
    disposition: string | null;
    method: string | null;
  }[];
}

export interface RomanTargets {
  kind: RomanKind;
  rows: RomanTarget[];
  total: number;
  limit: number;
  offset: number;
}

export interface RomanExposure {
  /** The file set's name at MAST. */
  file_set: string;
  detector: number;
  filter: string;
  started_at: string;
  exposure_s: number | null;
  program: number;
  title: string | null;
}

export interface RomanExposures {
  target: string;
  host: string;
  ra_deg: number | null;
  dec_deg: number | null;
  rows: RomanExposure[];
  total: number;
  limit: number;
  offset: number;
}
