"""Candidate clustering ER rules (pure — identity.build._cluster_star operates on plain dicts)."""

from identity.build import _FILED, _FILED_BY_EPOCH, Filing, _cluster_star


def _obs(id_type, value, xsource, period, planet_name=None, filed=None):
    return {"id_type": id_type, "value": value, "xsource": xsource,
            "period": period, "planet_name": planet_name, "filed": filed}


def _members(clusters) -> list[set]:
    return [{value for _id_type, value in c["groups"]} for c in clusters]


def test_same_designation_two_sources_one_candidate():
    # The same TOI number seen by ExoFOP and the Archive is one candidate carrying both sources.
    clusters, ambiguous = _cluster_star([
        _obs("toi", "101.01", "exofop", 1.43),
        _obs("toi", "101.01", "nea", 1.43),
    ])
    assert len(clusters) == 1
    assert ambiguous == []
    group = clusters[0]["groups"][("toi", "101.01")]
    assert group["xsources"] == {"exofop", "nea"}


def test_cross_designation_period_unification():
    # A TOI and a confirmed planet (ps name) on the same star with matching period -> one candidate.
    clusters, ambiguous = _cluster_star([
        _obs("toi", "174.01", "exofop", 3.7695),
        _obs("name", "HD 3167 b", "nea", 3.7700, planet_name="HD 3167 b"),
    ])
    assert len(clusters) == 1
    assert ambiguous == []
    cluster = clusters[0]
    assert set(cluster["groups"].keys()) == {("toi", "174.01"), ("name", "HD 3167 b")}
    # 'name' sorts first so it seeds; the TOI joins by period and is audited as such (no silent
    # merge) — exactly one group carries the period-match rule.
    assert cluster["join_rule"][("name", "HD 3167 b")] == "candidate_seed"
    assert cluster["join_rule"][("toi", "174.01")] == "period_match<1pct"


def test_distinct_periods_stay_separate():
    clusters, ambiguous = _cluster_star([
        _obs("name", "K b", "nea", 5.00, planet_name="K b"),
        _obs("name", "K c", "nea", 12.00, planet_name="K c"),
    ])
    assert len(clusters) == 2
    assert ambiguous == []


def test_ambiguous_period_is_flagged_not_merged():
    # A period that matches TWO existing clusters must NOT be silently merged; it is flagged.
    clusters, ambiguous = _cluster_star([
        _obs("name", "A", "nea", 5.00, planet_name="A"),   # seeds cluster @5.00
        _obs("name", "C", "nea", 5.06, planet_name="C"),   # 1.2% from A -> new cluster @5.06
        _obs("toi", "9.01", "exofop", 5.03),               # 0.6% from A, 0.59% from C -> ambiguous
    ])
    assert len(ambiguous) == 1
    flagged_group, competing = ambiguous[0]
    assert flagged_group["id_type"] == "toi"
    assert set(competing) == {("name", "A"), ("name", "C")}


def test_null_period_never_unifies():
    clusters, ambiguous = _cluster_star([
        _obs("koi", "K1.01", "nea", None),
        _obs("toi", "2.01", "exofop", None),
    ])
    assert len(clusters) == 2
    assert ambiguous == []


def test_two_numbers_of_one_catalog_never_share_a_candidate():
    """K01101.02 is a second signal 0.0008% from K01101.01, the period of Kepler-768 b."""
    clusters, ambiguous = _cluster_star([
        _obs("koi", "K01101.01", "nea", 11.391), _obs("koi", "K01101.02", "nea", 11.3911),
        _obs("name", "Kepler-768 b", "nea", 11.391, planet_name="Kepler-768 b"),
    ])
    assert _members(clusters) == [{"Kepler-768 b", "K01101.01"}, {"K01101.02"}]
    assert clusters[1]["apart_from"] == [("name", "Kepler-768 b")]
    assert ambiguous == []


def test_two_planet_names_never_share_a_candidate():
    clusters, _ = _cluster_star([
        _obs("name", "X b", "nea", 10.0, planet_name="X b"),
        _obs("name", "X c", "nea", 10.05, planet_name="X c")])
    assert _members(clusters) == [{"X b"}, {"X c"}]


def test_reports_by_different_people_share_a_candidate():
    clusters, _ = _cluster_star([
        _obs("ctoi", f"100029948.0{i}", "exofop", period)
        for i, period in enumerate((2.7778, 2.775, 2.7783), start=1)])
    assert _members(clusters) == [{"100029948.01", "100029948.02", "100029948.03"}]


def test_a_report_at_the_multiple_tess_lists_follows_the_toi():
    """TOI 2285.01 is listed at twice the period of TOI-2285 b, and reports of it repeat that."""
    clusters, _ = _cluster_star([
        _obs("name", "TOI-2285 b", "nea", 13.6351, planet_name="TOI-2285 b"),
        _obs("toi", "2285.01", "nea", 27.2672, filed=Filing("TOI-2285 b", *_FILED)),
        _obs("ctoi", "329148988.01", "exofop", 27.27)])
    assert _members(clusters) == [{"TOI-2285 b", "2285.01", "329148988.01"}]


def test_the_toi_at_the_planets_own_period_comes_before_one_filed_by_its_epoch():
    """NASA files TOI 941.02, which has no period, under TOI-941 b; 941.01 has the planet's."""
    clusters, ambiguous = _cluster_star([
        _obs("toi", "941.02", "nea", None, filed=Filing("TOI-941 b", *_FILED_BY_EPOCH)),
        _obs("toi", "941.01", "nea", 8.5145626),
        _obs("name", "TOI-941 b", "nea", 8.5146, planet_name="TOI-941 b")])
    assert _members(clusters) == [{"TOI-941 b", "941.01"}, {"941.02"}]
    assert clusters[1]["apart_from"] == [("name", "TOI-941 b")]
    assert ambiguous == []


def test_a_report_between_two_planets_does_not_keep_a_toi_from_its_own():
    clusters, ambiguous = _cluster_star([
        _obs("ctoi", "1.01", "exofop", 10.07), _obs("toi", "9.01", "nea", 10.0),
        _obs("name", "X b", "nea", 10.0, planet_name="X b"),
        _obs("name", "X c", "nea", 10.15, planet_name="X c")])
    assert _members(clusters) == [{"X b", "9.01"}, {"X c"}, {"1.01"}]
    assert [group["value"] for group, _ in ambiguous] == ["1.01"]
