"""The stored citation is NASA's HTML: the page gets its text (tags stripped, entities decoded) and,
when it links to a place the Archive's references really use, that address. Nothing else."""

import pytest

from api.queries import _clean_ref, _ref_url


def test_strips_the_anchor_and_decodes_named_entities():
    ref = (
        "<a refstr=GAJDOS_ET_AL__2019 href=https://ui.adsabs.harvard.edu/abs/x>"
        "Gajdo&scaron; et al. 2019</a>"
    )
    assert _clean_ref(ref) == "Gajdoš et al. 2019"


def test_decodes_an_escaped_ampersand_once():
    assert _clean_ref("<a href=x>Fulton &amp; Petigura 2018</a>") == "Fulton & Petigura 2018"


def test_a_decoded_angle_bracket_is_text_not_a_tag():
    assert _clean_ref("<a href=x>R &lt; 2 R&oplus; sample</a>") == "R < 2 R⊕ sample"


def test_empty_and_missing_refs_pass_through():
    assert _clean_ref(None) is None
    assert _clean_ref("") == ""
    assert _clean_ref("<a href=x></a>") is None


ADS = "https://ui.adsabs.harvard.edu/abs/2017Natur.542..456G/abstract"


@pytest.mark.parametrize("tag, url", [
    # as the Archive writes it: no quotes, more attributes on either side
    (f"<a refstr=GILLON_ET_AL__2017 href={ADS} target=ref> Gillon et al. 2017 </a>", ADS),
    (f'<A class=x HREF="{ADS}">Gillon et al. 2017</A>', ADS),
    # an ampersand in the address, written raw (29,220 references) or as an entity
    ("<a href=https://ui.adsabs.harvard.edu/abs/2017A&A...600L..10C/abstract>Crida</a>",
     "https://ui.adsabs.harvard.edu/abs/2017A&A...600L..10C/abstract"),
    ("<a href=https://ui.adsabs.harvard.edu/abs/2017A&amp;A...600L..10C/abstract>Crida</a>",
     "https://ui.adsabs.harvard.edu/abs/2017A&A...600L..10C/abstract"),
    ("<a href=https://exoplanetarchive.ipac.caltech.edu/docs/Kepler_KOI_docs.html>DR25</a>",
     "https://exoplanetarchive.ipac.caltech.edu/docs/Kepler_KOI_docs.html"),
    ("<a href=https://exofop.ipac.caltech.edu/tess/view_toi.php>ExoFOP</a>",
     "https://exofop.ipac.caltech.edu/tess/view_toi.php"),
    ("<a href=https://www.proceedings.bas.bg/index.php/cr/article/view/952>Antonov et. al</a>",
     "https://www.proceedings.bas.bg/index.php/cr/article/view/952"),
])
def test_the_address_behind_a_citation(tag, url):
    assert _ref_url(tag) == url


@pytest.mark.parametrize("tag", [
    None,
    "",
    "Gillon et al. 2017",
    "<a refstr=X>no address</a>",
    "<a href=/docs/pscp_calc.html target=_blank>Calculated Value</a>",
    "<a href=http://www.nature.com/articles/x>not encrypted</a>",
    "<a href=javascript:alert(1)>a script</a>",
    "<a href=//ui.adsabs.harvard.edu/abs/x>no scheme</a>",
    "<a href=https://example.org/ui.adsabs.harvard.edu>another host</a>",
    "<a href=https://ui.adsabs.harvard.edu.example.org/abs/x>a longer host</a>",
    "<a href=https://ui.adsabs.harvard.edu@example.org/abs/x>a user name</a>",
    "<a href=https://ui.adsabs.harvard.edu:8443/abs/x>a port</a>",
    "<a href=https://[ui.adsabs.harvard.edu/abs/x>not an address at all</a>",
    "<b data-href=https://ui.adsabs.harvard.edu/abs/x>not a link</b>",
])
def test_no_address_unless_it_is_https_on_a_host_the_archive_cites(tag):
    assert _ref_url(tag) is None
