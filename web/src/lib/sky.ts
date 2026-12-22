/* The sky over an observatory: when it is dark there, and when a target is up. The API answers
   this for the window it is asked about; the page needs it before it asks, to start the form on a
   night that makes sense and to name the next one. The formulas are the API's own
   (api/routers/twoskies.py), and both are held to the same astropy altitudes in their tests. */

const RAD = Math.PI / 180;
const DAY_MS = 86_400_000;
const MINUTE_MS = 60_000;
/** The epoch the angles below are counted from, 2000-01-01 12:00 UTC. */
const J2000_MS = Date.UTC(2000, 0, 1, 12);

/** The forecast counts a crossing while the target is at least this high (min_alt_deg). */
export const MIN_ALT_DEG = 20;
/** The sky counts as dark once the Sun is this far below the horizon (DARK_SUN_ALT_DEG). */
export const DARK_SUN_ALT_DEG = -12;
/** The page offers a window a tenth of a degree inside both limits, so that the API never finds
    the first minute of one on the wrong side. */
const MARGIN_DEG = 0.1;
/** A target that never stands higher than this at a place is offered no window there. */
export const PLAN_ALT_DEG = MIN_ALT_DEG + MARGIN_DEG;

export interface Place {
  /** Degrees, north and east positive. */
  lat: number;
  lon: number;
}

export interface SkyPoint {
  ra_deg: number;
  dec_deg: number;
}

/** Where a star of the catalogs stands on the equator of the date. The catalogs give its place on
    the axes of the year 2000, and by 2026 the Earth's own have turned 0.38 degrees away from
    those (precession, IAU 1976). */
export function ofDate(star: SkyPoint, ms: number): SkyPoint {
  const t = (ms - J2000_MS) / DAY_MS / 36_525;
  const angle = (a: number, b: number, c: number) => (((a + (b + c * t) * t) * t) / 3600) * RAD;
  const zeta = angle(2306.2181, 0.30188, 0.017998);
  const z = angle(2306.2181, 1.09468, 0.018203);
  const theta = angle(2004.3109, -0.42665, -0.041833);
  const ra = star.ra_deg * RAD + zeta;
  const dec = star.dec_deg * RAD;
  const x = Math.cos(theta) * Math.cos(dec) * Math.cos(ra) - Math.sin(theta) * Math.sin(dec);
  const y = Math.cos(dec) * Math.sin(ra);
  const up = Math.sin(theta) * Math.cos(dec) * Math.cos(ra) + Math.cos(theta) * Math.sin(dec);
  return { ra_deg: (Math.atan2(y, x) + z) / RAD, dec_deg: Math.asin(up) / RAD };
}

/** Height above the horizon at a moment (epoch ms), in degrees, of a point on the equator of the
    date. */
function height(point: SkyPoint, at: Place, ms: number): number {
  const days = (ms - J2000_MS) / DAY_MS;
  const sidereal = 280.46061837 + 360.98564736629 * days + at.lon;
  const hour = (sidereal - point.ra_deg) * RAD;
  const dec = point.dec_deg * RAD;
  const lat = at.lat * RAD;
  return (
    Math.asin(Math.sin(lat) * Math.sin(dec) + Math.cos(lat) * Math.cos(dec) * Math.cos(hour)) / RAD
  );
}

/** Height of a star of the catalogs above the horizon at a moment (epoch ms), in degrees. */
export function altitude(star: SkyPoint, at: Place, ms: number): number {
  return height(ofDate(star, ms), at, ms);
}

/** Height of the Sun, from the low-precision formula of the Astronomical Almanac. */
export function sunAltitude(at: Place, ms: number): number {
  const days = (ms - J2000_MS) / DAY_MS;
  const anomaly = (357.528 + 0.9856003 * days) * RAD;
  const lon =
    (280.46 + 0.9856474 * days + 1.915 * Math.sin(anomaly) + 0.02 * Math.sin(2 * anomaly)) * RAD;
  const tilt = (23.439 - 0.0000004 * days) * RAD;
  const sun = {
    ra_deg: Math.atan2(Math.cos(tilt) * Math.sin(lon), Math.cos(lon)) / RAD,
    dec_deg: Math.asin(Math.sin(tilt) * Math.sin(lon)) / RAD,
  };
  return height(sun, at, ms);
}

/** The highest a point on the equator of the date ever stands at a place. */
export function culmination(point: SkyPoint, at: Place): number {
  return 90 - Math.abs(at.lat - point.dec_deg);
}

/** A moment as the site's mean solar clock shows it, in a Date to be read with its UTC fields.
    The Sun is highest at about 12:00 on that clock, whatever the time zone says. */
export function solarTime(at: Place, ms: number): Date {
  // the Earth turns one degree in four minutes; to the minute, like the field this explains
  return new Date(Math.round(ms / MINUTE_MS + at.lon * 4) * MINUTE_MS);
}

/** The next 22:00 on the site's solar clock (epoch ms, a whole minute): late enough to be dark
    at every preset on every date, early enough to be tonight. */
export function nextEvening(at: Place, now: number): number {
  const shift = at.lon * 4 * MINUTE_MS;
  const evening = Math.floor((now + shift) / DAY_MS) * DAY_MS + 22 * 3_600_000 - shift;
  const next = evening > now ? evening : evening + DAY_MS;
  return Math.round(next / MINUTE_MS) * MINUTE_MS;
}

/** The last noon on the site's solar clock before a moment: where the night around it begins. */
export function noonBefore(at: Place, ms: number): number {
  const shift = at.lon * 4 * MINUTE_MS - DAY_MS / 2;
  return Math.floor((ms + shift) / DAY_MS) * DAY_MS - shift;
}

/** The shortest forecast the form offers, in minutes. */
const SHORTEST = 30;

/** From when to when a target is up in the dark (epoch ms). */
export interface DarkWindow {
  from: number;
  to: number;
}

/** The next stretch in which the target is up and the sky is dark for `minutes`, no earlier than
    `from`; null when the target never climbs high enough there. A shorter one of half an hour is
    the answer when the next night has no better: a planet that goes down soon after dusk is gone
    for months, and an observer wants to hear of tonight. A target that is never up for that long
    gets the next night on which it is up in the dark for all it has. */
export function nextDarkWindow(
  target: SkyPoint,
  at: Place,
  from: number,
  minutes: number,
): DarkWindow | null {
  // once for the whole search: a year moves a star by a hundredth of a degree or two
  const point = ofDate(target, from);
  const high = PLAN_ALT_DEG;
  const dark = DARK_SUN_ALT_DEG - MARGIN_DEG;
  const lat = at.lat * RAD;
  const dec = point.dec_deg * RAD;
  // the hour angle at which the target passes the limit on its way down
  const cosSetting =
    (Math.sin(high * RAD) - Math.sin(lat) * Math.sin(dec)) / (Math.cos(lat) * Math.cos(dec));
  if (cosSetting >= 1) return null;
  const minutesUp = (1436 * Math.acos(Math.max(-1, cosSetting))) / Math.PI;
  const step = 5 * MINUTE_MS;
  // a stretch always holds five-minute marks that span it to within two steps
  const has = Math.max(0, minutesUp - 10);
  const [whole, some] = [minutes, SHORTEST].map((m) => Math.min(m, has) * MINUTE_MS);
  let begin: number | null = null;
  let short: DarkWindow | null = null;
  // a year brings every target clear of the Sun once
  for (let t = Math.ceil(from / step) * step; t < from + 370 * DAY_MS; t += step) {
    if (height(point, at, t) >= high && sunAltitude(at, t) < dark) {
      begin ??= t;
      continue;
    }
    if (begin !== null) {
      const found = { from: begin, to: t - step };
      if (found.to - begin >= whole) return found;
      if (found.to - begin >= some) short ??= found;
      begin = null;
    }
    if (short && t > short.to + DAY_MS) return short;
  }
  return short;
}
