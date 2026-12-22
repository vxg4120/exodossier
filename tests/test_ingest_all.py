"""scripts/ingest_all.py as the nightly sees it: one bad source stops no other, the exit code and a
"!!" line report it, and a source that never finishes is stopped."""

import pathlib
import subprocess
import sys
import textwrap
from types import SimpleNamespace

import pytest

from ingest import loaders
from scripts import ingest_all

ROOT = pathlib.Path(ingest_all.__file__).resolve().parent.parent


def _loader(name, outcome):
    def run(conn):
        if isinstance(outcome, Exception):
            raise outcome
        return outcome(conn) if callable(outcome) else outcome

    run.__name__ = name
    return run


def _no_database():
    return SimpleNamespace(close=lambda: None)


@pytest.fixture
def ingest(monkeypatch):
    """``ingest(loader, ...)`` runs these instead of the real ones."""
    def run(*pulls):
        monkeypatch.setattr(loaders, "ALL_LOADERS", list(pulls))
        return ingest_all.main()

    return run


def test_a_failed_source_stops_no_other_and_is_reported(ingest, monkeypatch, capsys):
    monkeypatch.setattr(ingest_all, "get_conn", _no_database)
    assert ingest(_loader("run_ps", RuntimeError("503 from the Archive")), _loader("run_koi", 9564),
                  _loader("run_roman_exposures", RuntimeError("no results"))) == 1
    said = capsys.readouterr().out.splitlines()
    assert said[-4:] == [
        "run_ps: ERROR: 503 from the Archive", "run_koi: 9564",
        "run_roman_exposures: ERROR: no results",
        "!! exo sources that failed tonight: run_ps, run_roman_exposures",
    ]


def test_a_good_night_exits_0_and_alerts_nobody(ingest, monkeypatch, capsys):
    monkeypatch.setattr(ingest_all, "get_conn", _no_database)
    assert ingest(_loader("run_ps", 40442), _loader("run_roman_footprints", 0)) == 0
    assert "!!" not in capsys.readouterr().out


@pytest.mark.db
def test_a_statement_that_fails_does_not_take_the_next_source_with_it(ingest, capsys):
    """On one shared connection the loaders after it fail too: "current transaction is aborted"."""
    assert ingest(_loader("bad", lambda conn: conn.execute("SELECT no_such_column FROM star")),
                  _loader("good", lambda conn: conn.execute("SELECT 7").fetchone()[0])) == 1
    assert "good: 7" in capsys.readouterr().out.splitlines()


def test_a_source_that_never_finishes_its_answer_is_stopped():
    """A server that sends a byte now and then never trips the request's timeout. The clock runs
    3,600 times faster here."""
    program = textwrap.dedent("""
        import faulthandler, runpy, time, types
        import common.db
        from ingest import loaders

        real = faulthandler.dump_traceback_later
        faulthandler.dump_traceback_later = lambda s, **options: real(s / 3600, **options)
        common.db.get_conn = lambda: types.SimpleNamespace(close=lambda: None)

        def run_trickle(conn):
            time.sleep(60)

        loaders.ALL_LOADERS = [run_trickle]
        runpy.run_path("scripts/ingest_all.py", run_name="__main__")
    """)
    ended = subprocess.run([sys.executable, "-c", program], cwd=ROOT, capture_output=True,
                           text=True, timeout=30)
    assert ended.returncode == 1
    assert "Timeout" in ended.stderr and "run_trickle" in ended.stderr
