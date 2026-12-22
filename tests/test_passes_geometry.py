"""The satellite forecast against skies whose answer is known, with no database.

``/passes`` reads its satellites from the foreign ``oei`` catalog, which CI does not have, so its
geometry was only ever checked for shape. Here the catalog is stubbed: orbits are aimed at the
target's line of sight, and what the forecast lists is held to the same satellites followed five
times a second with nothing skipped. The Sun is held to altitudes computed with astropy, which
the page's own sky (web/src/lib/sky.ts) is held to as well.
"""

import datetime as dt
import json
import math
import re
from pathlib import Path

import erfa
import numpy as np
import pytest

from api.routers import twoskies

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = json.loads((ROOT / "web/src/__tests__/sky-altitudes.json").read_text())["altitudes"]

MU, EARTH_KM = 398600.4418, 6378.137
# the service takes a start within ten years of today, so the dates carry the current year
YEAR = dt.date.today().year
NIGHT = dt.datetime(YEAR, 12, 22, 5, 0, tzinfo=dt.UTC)  # late evening at Kitt Peak, Sun -57
TOI_700 = (97.0957, -65.5785)
GJ_1214 = (258.8315, 4.9602)
CNC_55 = (133.147, 28.33)


class _NoOperators:
    """The one query left in /passes once the catalog is stubbed: who owns what was found."""

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        assert "satellite_operator" in sql

    def fetchall(self):
        return []


def _forecast(monkeypatch, rows, target, start, **params):
    built = twoskies._build_satrecs(rows)
    monkeypatch.setattr(twoskies, "_get_catalog", lambda _db: (*built, False))
    params = {"max_results": 2000, "site": "kitt_peak"} | params
    return twoskies.passes(_NoOperators(), ra=target[0], dec=target[1],
                           datetime=start.isoformat(), **params)


def _direction(ra, dec):
    a, d = math.radians(ra), math.radians(dec)
    return np.array([math.cos(d) * math.cos(a), math.cos(d) * math.sin(a), math.sin(d)])


def _on_date(target, when):
    """Where a catalog position (axes of 2000) stands on the satellites' axes, those of the date."""
    return erfa.pmat76(twoskies._to_jd(when), 0.0) @ _direction(*target)


def _radec(way, when):
    """The catalog position of a direction on the satellites' axes at that moment."""
    x, y, z = way @ erfa.pmat76(twoskies._to_jd(when), 0.0)
    return math.degrees(math.atan2(y, x)) % 360.0, math.degrees(math.asin(z))


def _site_at(site, when):
    """The site (km) and its vertical in the satellites' frame, at each datetime of ``when``."""
    _, lat, lon, elev = twoskies.SITES[site]
    fixed = twoskies._observer_ecef(lat, lon, elev)
    turn = np.array([math.radians((280.46061837 + 360.98564736629 * (
        twoskies._to_jd(t) - 2451545.0)) % 360.0) for t in when])
    c, s = np.cos(turn), np.sin(turn)
    return [np.stack([c * v[0] - s * v[1], s * v[0] + c * v[1], 0 * c + v[2]], 1) for v in fixed]


def _overhead(site, when):
    """The point of the sky straight above the site at that moment."""
    return _radec(_site_at(site, [when])[1][0], when)


def _orbit(norad, when, over_km, heading_deg):
    """Elements of a circular orbit that is at the inertial point ``over_km`` at ``when``."""
    r = float(np.linalg.norm(over_km))
    out = over_km / r
    east = np.cross([0.0, 0.0, 1.0], out)
    east /= np.linalg.norm(east)
    h = math.radians(heading_deg)
    pole = np.cross(out, math.cos(h) * np.cross(out, east) + math.sin(h) * east)
    node = np.cross([0.0, 0.0, 1.0], pole)
    node /= np.linalg.norm(node)
    along = math.degrees(math.atan2(np.dot(np.cross(node, out), pole), np.dot(node, out)))
    return {
        "norad_id": norad, "canonical_name": f"SAT-{norad}", "satellite_id": norad, "epoch": when,
        "mean_motion": math.sqrt(MU / r**3) * 86400.0 / (2.0 * math.pi), "eccentricity": 0.0,
        "inclination": math.degrees(math.acos(pole[2])),
        "ra_of_asc_node": math.degrees(math.atan2(node[1], node[0])) % 360.0,
        "arg_of_pericenter": 0.0, "mean_anomaly": along % 360.0, "bstar": 0.0,
        "perigee_km": r - EARTH_KM, "apogee_km": r - EARTH_KM,
    }


def _above(site_km, up, way, alt_km):
    """The point at ``alt_km`` above the ground in the direction ``way`` from the site."""
    reach = EARTH_KM + alt_km
    b = float(site_km @ way)
    return site_km + way * (-b + math.sqrt(b * b - float(site_km @ site_km) + reach**2))


def _aimed_at(target, site, start, minutes, count, spread_deg, seed=5):
    """Satellites that each pass within ``spread_deg`` of the target at some moment of the window,
    from every direction, at the heights of the big constellations."""
    rng = np.random.default_rng(seed)
    way = _on_date(target, start)
    aside = np.cross(way, [0.0, 0.0, 1.0])
    aside /= np.linalg.norm(aside)
    rows = []
    for i in range(count):
        when = start + dt.timedelta(seconds=float(rng.uniform(0, minutes * 60)))
        (site_km,), (up,) = _site_at(site, [when])
        off, round_ = math.radians(rng.uniform(0, spread_deg)), rng.uniform(0, 2 * math.pi)
        tilt = math.cos(round_) * aside + math.sin(round_) * np.cross(way, aside)
        seen = math.cos(off) * way + math.sin(off) * tilt
        alt_km = rng.choice([350.0, 540.0, 560.0, 1200.0])
        rows.append(_orbit(i + 1, when, _above(site_km, up, seen, alt_km), rng.uniform(0, 360)))
    return rows


def _followed(rows, target, site, start, minutes, min_alt=20.0):
    """The truth: every satellite five times a second. {norad: (closest separation, second)}, over
    the moments at which the target is above ``min_alt`` and the satellite above the horizon."""
    arr, _, norads = twoskies._build_satrecs(rows)
    tenths = np.arange(0, minutes * 300 + 1) / 5.0
    at = [start + dt.timedelta(seconds=float(s)) for s in tenths]
    jd = twoskies._to_jd(start)
    err, pos, _ = arr.sgp4(np.full(tenths.size, jd), tenths / 86400.0)
    site_km, up = _site_at(site, at)
    way = pos - site_km
    way /= np.linalg.norm(way, axis=-1, keepdims=True)
    v = _on_date(target, start)
    counts = (err == 0) & ((way * up).sum(-1) > 0) & (up @ v >= math.sin(math.radians(min_alt)))
    sep = np.where(counts, np.degrees(np.arccos(np.clip(way @ v, -1.0, 1.0))), np.inf)
    j = sep.argmin(1)
    return {int(n): (float(sep[i, j[i]]), float(tenths[j[i]])) for i, n in enumerate(norads)}


# --------------------------------------------------------------------------------- crossings
def test_a_satellite_that_crosses_between_two_samples_is_listed(monkeypatch):
    """Dead centre 15 seconds after the start, halfway between two 30-second samples, a satellite
    540 km up is 10 degrees away at both. It crosses the target all the same."""
    when = NIGHT + dt.timedelta(seconds=15)
    (site_km,), (up,) = _site_at("kitt_peak", [when])
    row = _orbit(1, when, _above(site_km, up, up, 540.0), heading_deg=50.0)
    _, pos, _ = twoskies._build_satrecs([row])[0].sgp4(
        np.array([twoskies._to_jd(NIGHT)]), np.array([15.0 / 86400.0]))
    way = pos[0, 0] - site_km
    target = _radec(way / np.linalg.norm(way), when)
    body = _forecast(monkeypatch, [row], target, NIGHT, window_min=5, sep_deg=1.0)
    assert body["n_found"] == 1
    assert body["passes"][0]["closest_sep_deg"] < 0.1
    assert body["passes"][0]["time_utc"] == f"{YEAR}-12-22T05:00:15Z"


@pytest.mark.parametrize(("site", "target", "minutes", "radius"), [
    ("paranal", TOI_700, 10, 5.0),
    ("paranal", TOI_700, 5, 0.5),
    ("kitt_peak", CNC_55, 10, 30.0),
])
def test_every_crossing_is_found_and_none_is_invented(monkeypatch, site, target, minutes, radius):
    rows = _aimed_at(target, site, NIGHT, minutes, count=150, spread_deg=2.0 * radius)
    truth = _followed(rows, target, site, NIGHT, minutes)
    body = _forecast(monkeypatch, rows, target, NIGHT, site=site, window_min=minutes,
                     sep_deg=radius)
    listed = {p["norad"]: p for p in body["passes"]}
    inside = {n for n, (sep, _) in truth.items() if sep < radius}
    assert len(inside) > 40  # about half of the 150: a sky that tests both sides of the edge
    assert inside <= set(listed), f"{len(inside - set(listed))} of {len(inside)} missed"
    for norad, p in listed.items():
        sep, second = truth[norad]
        # five looks a second leave the truth itself up to 0.1 degrees wide of the closest point
        assert sep - 0.12 < p["closest_sep_deg"] < sep + 0.01
        at = dt.datetime.fromisoformat(p["time_utc"]) - NIGHT
        assert abs(at.total_seconds() - second) <= 1.0


def test_the_step_belongs_to_the_search_and_not_to_the_answer(monkeypatch):
    """Seven minutes do not divide into 120-second steps, and the last minute used to be left out
    of such a forecast altogether."""
    rows = _aimed_at(TOI_700, "paranal", NIGHT, 7, count=80, spread_deg=8.0)
    fine, coarse = (
        _forecast(monkeypatch, rows, TOI_700, NIGHT, site="paranal", window_min=7, step_sec=step)
        for step in (15, 120)
    )
    assert fine["n_found"] > 30
    assert coarse["passes"] == fine["passes"]
    last_minute = [p for p in coarse["passes"] if p["time_utc"] >= f"{YEAR}-12-22T05:06:00Z"]
    assert last_minute


def test_a_crossing_counts_only_while_the_target_is_up(monkeypatch):
    """55 Cnc climbs past the limit in the middle of this window: what crossed it before is not
    listed, and nothing at all is propagated for a target that stays down."""
    rows = _aimed_at(CNC_55, "kitt_peak", NIGHT, 60, count=60, spread_deg=4.0)
    limit = 29.0
    body = _forecast(monkeypatch, rows, CNC_55, NIGHT, min_alt_deg=limit)

    def crossed_above(alt):
        truth = _followed(rows, CNC_55, "kitt_peak", NIGHT, 60, min_alt=alt)
        return {n for n, (sep, _) in truth.items() if sep < 5.0}

    listed = {p["norad"] for p in body["passes"]}
    assert 15 < len(listed) < 45
    # The target passes the limit between two seconds, and the forecast counts whole ones. It
    # climbs a hundredth of a degree in three.
    assert crossed_above(limit + 0.01) <= listed <= crossed_above(limit - 0.01)
    assert body["target_visible"] is True

    class NeverPropagated:
        def sgp4(self, *_):
            raise AssertionError("propagated the catalog for a target that never rises")

    meta = twoskies._build_satrecs(rows)[1]
    monkeypatch.setattr(twoskies, "_get_catalog",
                        lambda _db: (NeverPropagated(), meta, np.arange(len(meta)), False))
    down = twoskies.passes(_NoOperators(), ra=TOI_700[0], dec=TOI_700[1],
                           datetime=NIGHT.isoformat())
    assert down["target_visible"] is False and down["n_found"] == 0
    assert down["n_considered"] == len(rows)


# ----------------------------------------------------------------- the Sun and the Earth's shadow
@pytest.mark.parametrize("ref", REFERENCE, ids=lambda r: f"{r['site']}-{r['utc'][:10]}")
def test_the_sun_and_the_target_stand_where_astropy_puts_them(ref):
    _, lat, lon, elev = twoskies.SITES[ref["site"]]
    window = twoskies._window(dt.datetime.fromisoformat(ref["utc"]), 60, lat, lon, elev)
    assert twoskies._altitude_deg(window.sun, window.up)[0] == pytest.approx(
        ref["sun_alt_deg"], abs=0.02)
    when = twoskies._to_jd(dt.datetime.fromisoformat(ref["utc"]))
    target = twoskies._star_direction(ref["ra_deg"], ref["dec_deg"], when)
    assert twoskies._altitude_deg(target, window.up)[0] == pytest.approx(
        ref["target_alt_deg"], abs=0.02)


def test_a_satellite_is_lit_on_the_day_side_or_clear_of_the_shadow():
    sun = np.array([1.0, 0.0, 0.0])
    where = {
        "over noon": ([7000.0, 0.0, 0.0], True),
        "over midnight": ([-7000.0, 0.0, 0.0], False),
        "over the terminator": ([1.0, 7000.0, 0.0], True),
        "past the terminator, still inside the shadow's width": ([-3000.0, 6300.0, 0.0], False),
        "past the terminator and high enough to clear it": ([-3000.0, 6500.0, 0.0], True),
        "over the pole at an equinox midnight": ([-10.0, 0.0, 7000.0], True),
    }
    lit = twoskies._in_sunlight(np.array([p for p, _ in where.values()]), sun)
    assert dict(zip(where, lit.tolist(), strict=True)) == {k: v for k, (_, v) in where.items()}


def test_at_midnight_in_december_nothing_overhead_can_leave_a_streak(monkeypatch):
    """Over Kitt Peak at local midnight the Earth's shadow reaches far above the constellations;
    when twilight has just ended, most of the same satellites are still in sunlight."""
    found = {}
    midnight, dusk = NIGHT.replace(hour=7, minute=10), NIGHT.replace(hour=1, minute=30)
    for name, start in (("midnight", midnight), ("dusk", dusk)):
        target = _overhead("kitt_peak", start + dt.timedelta(minutes=15))
        rows = _aimed_at(target, "kitt_peak", start, 30, count=40, spread_deg=4.0)
        rows = [r for r in rows if r["apogee_km"] < 600]  # the 350, 540 and 560 km orbits
        found[name] = _forecast(monkeypatch, rows, target, start, window_min=30)
        assert found[name]["dark"] is True and found[name]["n_found"] > 20
    assert (found["midnight"]["n_sunlit"], found["midnight"]["n_streaks"]) == (0, 0)
    assert not any(p["sunlit"] for p in found["midnight"]["passes"])
    assert found["dusk"]["n_streaks"] == found["dusk"]["n_sunlit"] > 0.6 * found["dusk"]["n_found"]


def test_a_forecast_for_the_daytime_says_so(monkeypatch):
    """HD 189733 stands high over Kitt Peak at 21:00 UTC in December, and so does the Sun."""
    start, target = NIGHT.replace(hour=21), (300.18, 22.71)
    rows = _aimed_at(target, "kitt_peak", start, 60, count=30, spread_deg=4.0)
    body = _forecast(monkeypatch, rows, target, start)
    assert body["sun_alt_deg"]["start"] == pytest.approx(30.1, abs=0.3)
    assert body["sun_alt_deg"]["end"] == pytest.approx(23.4, abs=0.3)
    assert body["sun_alt_deg"]["end"] < body["sun_alt_deg"]["middle"]
    assert body["dark"] is False and body["dark_parts"] == []
    # daylight is not folded into the target's own visibility, and the crossings are still listed
    assert body["target_visible"] is True and body["n_found"] > 20
    assert body["n_sunlit"] == body["n_found"] and body["n_streaks"] == 0
    assert not any(p["dark"] for p in body["passes"])


def test_a_window_across_the_end_of_twilight_says_which_part_is_dark(monkeypatch):
    start = NIGHT.replace(hour=0)  # the Sun passes -12 degrees at Kitt Peak at about 01:22 UTC
    target = _overhead("kitt_peak", start + dt.timedelta(minutes=85))
    rows = _aimed_at(target, "kitt_peak", start, 170, count=120, spread_deg=4.0)
    body = _forecast(monkeypatch, rows, target, start, window_min=170)
    assert body["dark"] is False
    (part,) = body["dark_parts"]
    assert part["end_utc"] == body["window"]["end_utc"] == f"{YEAR}-12-22T02:50:00Z"
    assert f"{YEAR}-12-22T01:10:00Z" < part["start_utc"] < f"{YEAR}-12-22T01:35:00Z"
    for p in body["passes"]:
        assert p["dark"] is (p["time_utc"] >= part["start_utc"])
    # only what crosses after the end of twilight and is still lit up there can leave a streak
    streaks = [p for p in body["passes"] if p["sunlit"] and p["dark"]]
    assert 0 < len(streaks) == body["n_streaks"] < body["n_sunlit"]


def test_a_capped_list_keeps_what_can_leave_a_streak(monkeypatch):
    start = NIGHT.replace(hour=1)
    target = _overhead("kitt_peak", start + dt.timedelta(minutes=30))
    rows = _aimed_at(target, "kitt_peak", start, 60, count=60, spread_deg=4.0)
    whole = _forecast(monkeypatch, rows, target, start)
    can = [p for p in whole["passes"] if p["sunlit"] and p["dark"]]
    assert 0 < len(can) < whole["n_found"]
    capped = _forecast(monkeypatch, rows, target, start, max_results=len(can))
    assert capped["truncated"] is True and capped["n_found"] == whole["n_found"]
    assert capped["passes"] == can  # closest first, as the whole list is


# ------------------------------------------------------------------------- the page and its mock
def test_the_mock_forecast_has_the_fields_the_api_returns(monkeypatch):
    mock = json.loads((ROOT / "web/src/api/fixtures/twoskies.json").read_text())["passes"]
    rows = _aimed_at(CNC_55, "kitt_peak", NIGHT, 60, count=20, spread_deg=3.0)
    body = _forecast(monkeypatch, rows, CNC_55, NIGHT)
    assert set(mock) == set(body)
    for part in ("window", "sun_alt_deg", "site"):
        assert set(mock[part]) == set(body[part])
    assert {frozenset(p) for p in mock["passes"]} == {frozenset(body["passes"][0])}
    assert mock["n_sunlit"] == sum(p["sunlit"] for p in mock["passes"])
    assert mock["n_streaks"] == sum(p["sunlit"] and p["dark"] for p in mock["passes"])


def test_the_page_knows_where_the_presets_are():
    """The page works out the site's night and the target's height by itself, so its copy of the
    presets has to stand on the same ground."""
    source = (ROOT / "web/src/api/twoskies.ts").read_text()
    page = {
        key: (float(lat), float(lon))
        for key, lat, lon in re.findall(
            r'key: "(\w+)".*?lat: (-?[\d.]+), lon: (-?[\d.]+)', source)
    }
    assert page == {key: (lat, lon) for key, (_, lat, lon, _) in twoskies.SITES.items()}
