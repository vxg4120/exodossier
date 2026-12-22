"""Extract per-attribute source claims into source_assertion (provenance before resolution).

One assertion per (attribute, source row), attached to the star/candidate through the crosswalk
(id_type + originating source + id_value). ps carries per-publication refs (pl_refname/st_refname)
so its competing rows stay distinguishable — this is the exoplanet analog of "SATCAT says X, GCAT
says Y", except ps disagrees with *itself* across publications. Idempotent within a rebuild; no
commit (the caller owns the transaction). Ported in shape from the satellite platform's
identity/assertions.py.

``source_key`` is the object the row is about (a TOI, a KOI, a planet name), also for a claim on
its host star: the rows of one star can differ, and a planet's page shows its own. Claims are
written in an order that depends on what they say and never on the order the rows arrived in,
because identity/resolve.py picks among equals by it.
"""

from __future__ import annotations

from identity.disagree import NUM_RE

# Each spec: (attribute, value_sql, unit, ref_sql, qualifier_sql, margins). All but the attribute
# and the unit are expressions over the aliased raw row `r`. A NULL value_sql yields no assertion
# for that row; a NULL qualifier is a plain value (db/migrations/0008 lists the others); margins are
# how much larger and how much smaller the value can be, NULL where the source does not say.
# ps.pl_trandep / pscomppars.pl_trandep are PERCENT -> convert to ppm (*10000) for a like-for-like
# depth comparison against the ppm sources.


def _claim(attribute, value_sql, unit, ref_sql="NULL", qualifier_sql="NULL",
           margins=("NULL", "NULL")) -> tuple:
    return attribute, value_sql, unit, ref_sql, qualifier_sql, margins


def _margin(*columns: str, factor: str = "") -> str:
    """The first of the raw row's ``columns`` with a number in it, without its sign: how far a
    value can be off to one side. A 0 is no margin but a cell somebody had to fill."""
    cells = (f"r.extra->>'{c}'" for c in columns)
    numbers = (f"CASE WHEN {c} ~ '{NUM_RE}' THEN abs(({c})::numeric) END" for c in cells)
    return f"NULLIF(COALESCE({', '.join(numbers)}){factor}, 0)"


def _off(column: str, mark: str = "err", factor: str = "") -> tuple[str, str]:
    """The Archive's margins of ``column``: up in *err1, and down in *err2."""
    return (_margin(f"{column}{mark}1", factor=factor), _margin(f"{column}{mark}2", factor=factor))


def _off_either_way(column: str) -> tuple[str, str]:
    """ExoFOP's margin of ``column``, one number for both directions. Its two lists spell the
    header differently."""
    both = _margin(f"{column} err", f"{column} Error")
    return both, both


def _limit(column: str) -> str:
    """The Archive's flag for a value that is a limit: 1 upper, -1 lower, 0 or blank neither."""
    return (f"CASE r.extra->>'{column}' WHEN '1' THEN 'upper_limit' "
            f"WHEN '-1' THEN 'lower_limit' END")


def _ref(column: str) -> str:
    """The publication the composite table took one value from (its *_reflink column)."""
    return f"NULLIF(r.extra->>'{column}', '')"


# The composite fills a missing radius in from the mass, or a missing mass in from the radius, and
# cites the result as "Calculated Value". 1,557 of its 6,438 radii are that (2026-12-22): every
# microlensing planet's, and 51 Peg b's. The site printed them as if somebody had measured them.
_RADIUS_QUALIFIER = (
    "CASE WHEN strpos(r.extra->>'pl_rade_reflink', 'CALCULATED_VALUE') > 0 THEN 'calculated' "
    f"ELSE {_limit('pl_radelim')} END"
)
_MASS_QUALIFIER = (
    f"COALESCE({_limit('pl_bmasselim')}, CASE r.mass_provenance "
    "WHEN 'M-R relationship' THEN 'calculated' WHEN 'Msini' THEN 'msini' END)"
)


def _list_period(margins: tuple[str, str]) -> tuple:
    """ExoFOP writes 0 for a period nobody knows: the planet was seen to transit once."""
    return _claim("period_days", "NULLIF(r.period_days, 0)", "days", margins=margins)


# The composite lists planets, and marks the ones that papers have questioned. Rows landed before
# the loader asked for the mark do not have it; ps, which carries the same one, answers for them.
_COMPOSITE_VERDICT = (
    "CASE WHEN COALESCE(r.extra->>'pl_controv_flag' = '1', r.pl_name IN "
    "(SELECT p.pl_name FROM raw_ps p WHERE p.pl_controv_flag = 1 "
    "AND p.ingest_run_id = (SELECT max(ingest_run_id) FROM raw_ps))) "
    "THEN 'CONTROVERSIAL' ELSE 'CONFIRMED' END"
)

_CANDIDATE_ATTRS = {
    "exofop_toi": [
        _list_period(_off_either_way("Period (days)")),
        _claim("planet_radius_re", "r.planet_radius_re", "R_earth",
               margins=_off_either_way("Planet Radius (R_Earth)")),
        _claim("depth_ppm", "r.depth_ppm", "ppm", margins=_off_either_way("Depth (ppm)")),
        _claim("duration_hr", "r.duration_hr", "hr", margins=_off_either_way("Duration (hours)")),
        _claim("epoch_bjd", "r.epoch_bjd", "bjd", margins=_off_either_way("Epoch (BJD)")),
        _claim("disposition", "r.tfopwg_disposition", None),
    ],
    "nea_toi": [
        _list_period(_off("pl_orbper")),
        _claim("planet_radius_re", "r.planet_radius_re", "R_earth", margins=_off("pl_rade")),
        _claim("depth_ppm", "r.depth_ppm", "ppm", margins=_off("pl_trandep")),
        _claim("duration_hr", "r.duration_hr", "hr", margins=_off("pl_trandurh")),
        _claim("epoch_bjd", "r.epoch_bjd", "bjd", margins=_off("pl_tranmid")),
        _claim("disposition", "r.tfopwg_disp", None),
    ],
    "exofop_ctoi": [
        _list_period(_off_either_way("Period (days)")),
        _claim("planet_radius_re", "r.planet_radius_re", "R_earth",
               margins=_off_either_way("Planet Radius (R_Earth)")),
        _claim("depth_ppm", "r.depth_ppm", "ppm", margins=_off_either_way("Depth ppm")),
        _claim("duration_hr", "r.duration_hr", "hr", margins=_off_either_way("Duration (hrs)")),
        _claim("epoch_bjd", "r.epoch_bjd", "bjd", margins=_off_either_way("Transit Epoch (BJD)")),
        _claim("disposition", "r.user_disposition", None),
    ],
    "koi": [
        _claim("period_days", "r.period_days", "days", margins=_off("koi_period", "_err")),
        _claim("planet_radius_re", "r.planet_radius_re", "R_earth",
               margins=_off("koi_prad", "_err")),
        _claim("depth_ppm", "r.depth_ppm", "ppm", margins=_off("koi_depth", "_err")),
        _claim("duration_hr", "r.duration_hr", "hr", margins=_off("koi_duration", "_err")),
        _claim("epoch_bjd", "r.epoch_bjd", "bjd", margins=_off("koi_time0bk", "_err")),
        _claim("disposition", "r.koi_disposition", None),
    ],
    "ps": [
        _claim("period_days", "r.period_days", "days", "r.pl_refname", _limit("pl_orbperlim"),
               _off("pl_orbper")),
        _claim("planet_radius_re", "r.planet_radius_re", "R_earth", "r.pl_refname",
               _limit("pl_radelim"), _off("pl_rade")),
        _claim("planet_mass_me", "r.planet_mass_me", "M_earth", "r.pl_refname", _MASS_QUALIFIER,
               _off("pl_bmasse")),
        _claim("semi_major_axis_au", "r.semi_major_axis_au", "au", "r.pl_refname",
               _limit("pl_orbsmaxlim"), _off("pl_orbsmax")),
        _claim("depth_ppm", "r.depth_pct * 10000", "ppm", "r.pl_refname",
               _limit("pl_trandeplim"), _off("pl_trandep", factor=" * 10000")),
        _claim("duration_hr", "r.duration_hr", "hr", "r.pl_refname", _limit("pl_trandurlim"),
               _off("pl_trandur")),
        _claim("epoch_bjd", "r.epoch_bjd", "bjd", "r.pl_refname", margins=_off("pl_tranmid")),
        _claim("disposition",
               "CASE WHEN r.pl_controv_flag = 1 THEN 'CONTROVERSIAL' ELSE r.soltype END",
               None, "r.pl_refname"),
    ],
    "pscomppars": [
        _claim("period_days", "r.period_days", "days", _ref("pl_orbper_reflink"),
               _limit("pl_orbperlim"), _off("pl_orbper")),
        _claim("planet_radius_re", "r.planet_radius_re", "R_earth", _ref("pl_rade_reflink"),
               _RADIUS_QUALIFIER, _off("pl_rade")),
        _claim("planet_mass_me", "r.planet_mass_me", "M_earth", _ref("pl_bmasse_reflink"),
               _MASS_QUALIFIER, _off("pl_bmasse")),
        _claim("semi_major_axis_au", "r.semi_major_axis_au", "au", _ref("pl_orbsmax_reflink"),
               _limit("pl_orbsmaxlim"), _off("pl_orbsmax")),
        _claim("depth_ppm", "r.depth_pct * 10000", "ppm", _ref("pl_trandep_reflink"),
               _limit("pl_trandeplim"), _off("pl_trandep", factor=" * 10000")),
        _claim("duration_hr", "r.duration_hr", "hr", _ref("pl_trandur_reflink"),
               _limit("pl_trandurlim"), _off("pl_trandur")),
        _claim("epoch_bjd", "r.epoch_bjd", "bjd", _ref("pl_tranmid_reflink"),
               margins=_off("pl_tranmid")),
        _claim("disposition", _COMPOSITE_VERDICT, None),
    ],
}
_STAR_ATTRS = {
    "exofop_toi": [
        _claim("teff_k", "r.teff_k", "K", margins=_off_either_way("Stellar Eff Temp (K)")),
        _claim("logg", "r.logg", "log_cgs", margins=_off_either_way("Stellar log(g) (cm/s^2)")),
        _claim("rstar_rsun", "r.rstar_rsun", "R_sun",
               margins=_off_either_way("Stellar Radius (R_Sun)")),
        _claim("tmag", "r.tmag", "mag"),
    ],
    "nea_toi": [
        _claim("teff_k", "r.teff_k", "K", margins=_off("st_teff")),
        _claim("logg", "r.logg", "log_cgs", margins=_off("st_logg")),
        _claim("rstar_rsun", "r.rstar_rsun", "R_sun", margins=_off("st_rad")),
        _claim("tmag", "r.tmag", "mag"),
    ],
    "koi": [
        _claim("teff_k", "r.teff_k", "K", margins=_off("koi_steff", "_err")),
        _claim("logg", "r.logg", "log_cgs", margins=_off("koi_slogg", "_err")),
        _claim("rstar_rsun", "r.rstar_rsun", "R_sun", margins=_off("koi_srad", "_err")),
    ],
    "ps": [
        _claim("teff_k", "r.teff_k", "K", "r.st_refname", _limit("st_tefflim"), _off("st_teff")),
        _claim("logg", "r.logg", "log_cgs", "r.st_refname", _limit("st_logglim"),
               _off("st_logg")),
        _claim("rstar_rsun", "r.rstar_rsun", "R_sun", "r.st_refname", _limit("st_radlim"),
               _off("st_rad")),
        _claim("mstar_msun", "r.mstar_msun", "M_sun", "r.st_refname", _limit("st_masslim"),
               _off("st_mass")),
        # The Archive lists one distance per system, except for microlensing, where the distance is
        # part of each published solution. Elsewhere the composite's row already says it.
        _claim("distance_pc",
               "CASE WHEN r.discovery_method = 'Microlensing' THEN r.distance_pc END", "pc",
               "COALESCE(NULLIF(r.extra->>'sy_refname', ''), r.pl_refname)",
               margins=_off("sy_dist")),
        # The magnitudes belong to the system and have a citation of their own. Cited to the paper
        # each row gives for the star, 51 Peg's TESS magnitude was credited to an article of 1995.
        _claim("vmag", "r.vmag", "mag", _ref("sy_refname")),
        _claim("tmag", "r.tmag", "mag", _ref("sy_refname")),
    ],
    "pscomppars": [
        _claim("teff_k", "r.teff_k", "K", _ref("st_teff_reflink"), _limit("st_tefflim"),
               _off("st_teff")),
        _claim("logg", "r.logg", "log_cgs", _ref("st_logg_reflink"), _limit("st_logglim"),
               _off("st_logg")),
        _claim("rstar_rsun", "r.rstar_rsun", "R_sun", _ref("st_rad_reflink"),
               _limit("st_radlim"), _off("st_rad")),
        _claim("mstar_msun", "r.mstar_msun", "M_sun", _ref("st_mass_reflink"),
               _limit("st_masslim"), _off("st_mass")),
        _claim("distance_pc", "r.distance_pc", "pc", _ref("sy_dist_reflink"),
               margins=_off("sy_dist")),
        _claim("vmag", "r.vmag", "mag", _ref("sy_vmag_reflink")),
        _claim("tmag", "r.tmag", "mag", _ref("sy_tmag_reflink")),
    ],
}

# (raw_table, source_token, object the row is about, crosswalk id_value, crosswalk id_type,
#  crosswalk origin-source, row filter). The crosswalk id joins the row back to its entity.
_CANDIDATE_SOURCES = [
    ("raw_exofop_toi", "exofop_toi", "r.toi", "r.toi", "toi", "exofop", "TRUE"),
    ("raw_nea_toi", "nea_toi", "r.toi", "r.toi", "toi", "nea", "TRUE"),
    ("raw_exofop_ctoi", "exofop_ctoi", "r.ctoi", "r.ctoi", "ctoi", "exofop", "TRUE"),
    ("raw_koi_cumulative", "koi", "r.kepoi_name", "r.kepoi_name", "koi", "nea", "TRUE"),
    ("raw_ps", "ps", "r.pl_name", "r.pl_name", "name", "nea", "TRUE"),
    ("raw_pscomppars", "pscomppars", "r.pl_name", "r.pl_name", "name", "nea", "TRUE"),
]
_STAR_SOURCES = [
    ("raw_exofop_toi", "exofop_toi", "r.toi", "r.tic_id", "tic", "exofop", "TRUE"),
    ("raw_nea_toi", "nea_toi", "r.toi", "r.tid", "tic", "nea", "TRUE"),
    ("raw_ps", "ps", "r.pl_name", "r.tic_id", "tic", "nea", "TRUE"),
    ("raw_pscomppars", "pscomppars", "r.pl_name", "r.tic_id", "tic", "nea", "TRUE"),
    ("raw_koi_cumulative", "koi", "r.kepoi_name", "r.kepid", "kic", "nea", "TRUE"),
    # A host with no TIC number (nearly every microlensing host) is known by its name alone.
    # Joined by TIC only, all 299 of those stars had no temperature, mass or distance.
    ("raw_ps", "ps", "r.pl_name", "r.hostname", "name", "nea", "r.tic_id IS NULL"),
    ("raw_pscomppars", "pscomppars", "r.pl_name", "r.hostname", "name", "nea",
     "r.tic_id IS NULL"),
]


def _latest_run(conn, table: str) -> int | None:
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT max(r.ingest_run_id) FROM {table} r "
            "JOIN ingest_run i ON i.ingest_run_id = r.ingest_run_id WHERE i.status = 'ok'"
        )
        return cur.fetchone()[0]


def _extract_one(
    conn, table, source, object_sql, id_value_sql, id_type, xsource, row_filter, entity_col, attrs,
    run
) -> None:
    # Of one planet's published solutions, the one NASA made its default is written last.
    default = "r.default_flag NULLS FIRST, " if table == "raw_ps" else ""
    with conn.cursor() as cur:
        for attribute, value_sql, unit, ref_sql, qualifier_sql, (up, down) in attrs:
            cur.execute(
                f"""
                INSERT INTO source_assertion
                    ({entity_col}, source_key, attribute, value, err_plus, err_minus, unit, source,
                     source_ref, qualifier, observed_at, ingest_run_id)
                SELECT ei.{entity_col}, {object_sql}, %(attr)s, ({value_sql})::text, {up}, {down},
                       %(unit)s, %(src)s, ({ref_sql}), ({qualifier_sql}), r.loaded_at,
                       r.ingest_run_id
                FROM {table} r
                JOIN entity_identifier ei
                  ON ei.id_type = %(id_type)s AND ei.source = %(xsource)s
                 AND ei.id_value = ({id_value_sql})::text AND ei.{entity_col} IS NOT NULL
                WHERE r.ingest_run_id = %(run)s AND ({value_sql}) IS NOT NULL
                  AND {object_sql} IS NOT NULL AND {row_filter}
                ORDER BY {object_sql}, {default}({ref_sql})::text, ({value_sql})::text
                """,
                {"attr": attribute, "unit": unit, "src": source, "id_type": id_type,
                 "xsource": xsource, "run": run},
            )


def extract(conn) -> None:
    """Extract candidate + star assertions from every source's latest snapshot."""
    for entity_col, sources, attrs in (("candidate_id", _CANDIDATE_SOURCES, _CANDIDATE_ATTRS),
                                       ("star_id", _STAR_SOURCES, _STAR_ATTRS)):
        for table, source, *spec in sources:
            run = _latest_run(conn, table)
            if run is not None:
                _extract_one(conn, table, source, *spec, entity_col, attrs[source], run)
