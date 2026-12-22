/* The question that a forecast answers, as the follow-up page's address asks it:
   /followup?ra=300.18&dec=22.71&name=HD+189733&site=la_palma&start=2026-12-23T19:30&minutes=60&within=5
   A planet's page hands over the first three. The rest is written when a forecast is run, so an
   observer can keep it for the night or send it to a colleague. */
import { SITES, type TwoSkyTarget } from "../api/twoskies";

/** The start field holds UTC, like every time on the page: read as the browser's own time zone, it
    asked for the middle of the day at half of the observatories. */
export const toField = (ms: number) => new Date(ms).toISOString().slice(0, 16);
export const fromField = (value: string) => (value ? Date.parse(`${value}Z`) : NaN);

/** What the form offers. */
export const MINUTES = [30, 60, 120, 180];
export const WITHIN_DEG = [1, 2, 5, 10];

export interface Question {
  target: TwoSkyTarget | null;
  /** The key of an observatory; null leaves the choice to the target. */
  site: string | null;
  /** As the start field holds it. An address with a target and a start asks for one forecast. */
  start: string | null;
  minutes: number;
  within: number;
}

/** A coordinate of the address, or null: `Number(null)` is 0, which is a place in the sky. */
function degrees(raw: string | null, low: number, high: number): number | null {
  const n = raw ? Number(raw) : NaN;
  return n >= low && n <= high ? n : null;
}

const oneOf = (values: number[], raw: string | null, plain: number) =>
  values.includes(Number(raw)) ? Number(raw) : plain;

/** What an address asks for. What it leaves out or gets wrong is the form's own default. */
export function readQuestion(params: URLSearchParams): Question {
  const [ra, dec] = [degrees(params.get("ra"), 0, 360), degrees(params.get("dec"), -90, 90)];
  const name = params.get("name") || "Selected candidate";
  const site = params.get("site");
  const start = params.get("start") ?? "";
  // there and back: a browser reads 30 February as 2 March, and would ask for that night
  const at = fromField(start);
  const known = !Number.isNaN(at) && toField(at) === start;
  return {
    target:
      ra === null || dec === null
        ? null
        : {
            candidate_id: null,
            candidate: name,
            host: name,
            tic_id: null,
            ra_deg: ra,
            dec_deg: dec,
            disposition: "", // the address does not carry it
            has_conflict: params.get("conflict") === "1",
            n_candidates: 1,
            category: "custom",
          },
    site: SITES.some((s) => s.key === site) ? site : null,
    start: known ? start : null,
    minutes: oneOf(MINUTES, params.get("minutes"), 60),
    within: oneOf(WITHIN_DEG, params.get("within"), 5),
  };
}

/** The address of a forecast. Nothing is left out as a default: it has to ask the same question when
    the defaults have changed, and the default start is another one every night. */
export function writeQuestion(q: Question & { target: TwoSkyTarget; site: string; start: string }): URLSearchParams {
  const { target } = q;
  return new URLSearchParams([
    ["ra", String(target.ra_deg)],
    ["dec", String(target.dec_deg)],
    ["name", target.host],
    ...(target.has_conflict ? [["conflict", "1"]] : []),
    ["site", q.site],
    ["start", q.start],
    ["minutes", String(q.minutes)],
    ["within", String(q.within)],
  ]);
}
