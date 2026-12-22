"""One origin: every hardcoded copy agrees with web/public/seo-routes.json, and the switch script
moves all of them at once (scripts/set_origin.py).

The site is about to leave exo.vibcreates.com for a domain of its own. The route table's
``site.origin`` is the source of truth; ``web/index.html`` (its canonical, share tags and JSON-LD)
and the README spell it out for readers that run no code. A copy that drifts would hand crawlers
two canonicals for one page, so these tests read the copies, not the table alone.

Pure: no database, no network. The script test runs on a copy of the scanned files under tmp_path.
"""

import json
import re
import shutil
from pathlib import Path

import pytest

from scripts import set_origin
from scripts.set_origin import (
    current_origin,
    normalize_origin,
    origin_pattern,
    scanned_files,
)

ROOT = Path(__file__).resolve().parent.parent
TABLE = json.loads((ROOT / "web/public/seo-routes.json").read_text(encoding="utf-8"))
ORIGIN = TABLE["site"]["origin"]
INDEX = (ROOT / "web/index.html").read_text(encoding="utf-8")
AUTHOR = "https://vibcreates.com/#vib"


def test_the_table_origin_is_a_bare_https_origin():
    assert ORIGIN == normalize_origin(ORIGIN)
    assert current_origin() == ORIGIN


def test_the_static_shell_points_every_self_reference_at_the_table_origin():
    """The canonical, og:url, both share images, the WebSite and Dataset ids and urls, and every
    DataDownload contentUrl: each of them names this site, so each starts with the origin."""
    refs = re.findall(r'<link rel="canonical" href="([^"]+)"', INDEX)
    refs += re.findall(r'<meta (?:property|name)="(?:og:url|og:image|twitter:image)" '
                       r'content="([^"]+)"', INDEX)
    ld = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>',
                              INDEX, re.S).group(1))
    graph = {node["@type"]: node for node in ld["@graph"]}
    for kind in ("WebSite", "Dataset"):
        refs += [graph[kind]["@id"], graph[kind]["url"]]
    refs += [d["contentUrl"] for d in graph["Dataset"]["distribution"]]
    assert len(refs) >= 12
    stray = [r for r in refs if not r.startswith(f"{ORIGIN}/")]
    assert stray == []
    # the author stays the person at vibcreates.com wherever the app is served from
    assert graph["WebSite"]["author"] == {"@id": AUTHOR}
    assert graph["Person"]["@id"] == AUTHOR


def test_the_readme_names_the_live_site():
    assert f"Live at <{ORIGIN}>" in (ROOT / "README.md").read_text(encoding="utf-8")


def test_no_scanned_file_names_a_retired_origin_or_this_host_another_way():
    """A former origin (recorded by the script) must be gone everywhere it scans, and this host
    may only appear as the exact origin (not over http, not on a port)."""
    host = re.escape(ORIGIN.split("://", 1)[1])
    other_forms = re.compile(rf"(?:http://{host}|https://{host}:\d)")
    retired = [origin_pattern(o) for o in TABLE["site"].get("former_origins", [])]
    offenders = []
    for path in scanned_files():
        if path == ROOT / "web/public/seo-routes.json":
            continue  # the table keeps the retired origins as the record of them
        text = path.read_text(encoding="utf-8")
        if other_forms.search(text) or any(p.search(text) for p in retired):
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://ExoDossier.org/", "https://exodossier.org"),
        ("  https://exodossier.org  ", "https://exodossier.org"),
        ("https://exodossier.org:8443", "https://exodossier.org:8443"),
    ],
)
def test_normalize_origin(raw, expected):
    assert normalize_origin(raw) == expected


@pytest.mark.parametrize(
    "raw",
    ["http://exodossier.org", "exodossier.org", "https://exodossier.org/app",
     "https://exodossier.org/?q=1", "https://user@exodossier.org", "https://localhost",
     "https://exodössier.org"],
)
def test_normalize_origin_refuses_anything_but_an_origin(raw):
    with pytest.raises(ValueError):
        normalize_origin(raw)


def test_the_pattern_matches_the_whole_origin_only():
    p = origin_pattern("https://exo.example.com")
    assert p.search('href="https://exo.example.com/target/1"')
    assert p.search("<https://exo.example.com>")
    assert not p.search("https://exo.example.com.evil/")
    assert not p.search("https://exo.example.community/")
    assert not p.search("https://exo.example.com:8443/")


def _copy_tree(dest: Path) -> None:
    for path in scanned_files():
        rel = path.relative_to(ROOT)
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest / rel)


def test_set_origin_moves_every_copy_and_nothing_else(tmp_path, capsys):
    _copy_tree(tmp_path)
    old = ORIGIN
    new = "https://exodossier.example"

    assert set_origin.main([new, "--dry-run"], root=tmp_path) == 0
    assert current_origin(tmp_path) == old  # a dry run changes nothing
    assert "would move" in capsys.readouterr().out

    assert set_origin.main([new + "/"], root=tmp_path) == 0
    assert current_origin(tmp_path) == new
    table = json.loads((tmp_path / "web/public/seo-routes.json").read_text(encoding="utf-8"))
    assert table["site"]["former_origins"][-1] == old
    left = [
        str(p.relative_to(tmp_path))
        for p in scanned_files(tmp_path)
        if p != tmp_path / "web/public/seo-routes.json"
        and origin_pattern(old).search(p.read_text(encoding="utf-8"))
    ]
    assert left == []
    index = (tmp_path / "web/index.html").read_text(encoding="utf-8")
    assert f'<link rel="canonical" href="{new}/" />' in index
    assert f'"contentUrl": "{new}/api/stats"' in index
    # the author entity and the satellite app are not this site
    assert index.count(AUTHOR) == INDEX.count(AUTHOR)
    attribution = (tmp_path / "web/src/api/fixtures/attribution.json").read_text(encoding="utf-8")
    assert "https://orbital.vibcreates.com/" in attribution
    assert f"Live at <{new}>" in (tmp_path / "README.md").read_text(encoding="utf-8")

    # running it again is a no-op; moving back un-retires the origin
    assert set_origin.main([new], root=tmp_path) == 0
    assert "nothing to do" in capsys.readouterr().out.splitlines()[-1]
    assert set_origin.main([old], root=tmp_path) == 0
    table = json.loads((tmp_path / "web/public/seo-routes.json").read_text(encoding="utf-8"))
    assert table["site"]["origin"] == old
    # the origins the site had already left stay recorded, ahead of the one just retired
    before = json.loads((ROOT / "web/public/seo-routes.json").read_text(encoding="utf-8"))
    kept = [o for o in before["site"].get("former_origins", []) if o not in (old, new)]
    assert table["site"]["former_origins"] == [*kept, new]


def test_set_origin_refuses_a_bad_origin(tmp_path, capsys):
    _copy_tree(tmp_path)
    assert set_origin.main(["http://exodossier.example"], root=tmp_path) == 2
    assert "https://" in capsys.readouterr().err
    assert current_origin(tmp_path) == ORIGIN
