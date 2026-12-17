"""Fixtures shared by the test files: the tiny database, and running a
nebo_alert command against it; the --live switch. The tests never
touch the real database or the network, but the live test, which runs
only when asked for (tests/test_live.py).

Copyright (C) 2026 nebo_alert authors (see AUTHORS.md)

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with this program.  If not, see <https://www.gnu.org/licenses/>.
"""
import sqlite3

import pytest
from typer.testing import CliRunner

from app import cli, db
from tests.common import AREAS, CENTRES, PLACES


def pytest_addoption(parser):
    """--live runs the live test (tests/test_live.py)."""
    parser.addoption("--live", action="store_true",
                     help="run the live test: real sources, ~6 min")


def pytest_configure(config):
    """Register the mark of the live test."""
    config.addinivalue_line(
        "markers", "live: needs the network and the database, takes "
        "minutes; run with --live (pipenv run live)")


def pytest_collection_modifyitems(config, items):
    """Skip the live test unless --live is given."""
    if config.getoption("--live"):
        return
    skip = pytest.mark.skip(reason="live test: pipenv run live")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(name="db_path")
def fixture_db_path(tmp_path):
    """A small database written by db.write(); returns its path."""
    path = str(tmp_path / "nebo_alert.db")
    db.write(path, AREAS, PLACES, CENTRES)
    return path


@pytest.fixture(name="conn")
def fixture_conn(db_path):
    """An open connection to the small database."""
    conn = db.connect(db_path)
    yield conn
    conn.close()


@pytest.fixture(name="run")
def fixture_run(monkeypatch, db_path):
    """Run a nebo_alert command against the small database."""
    monkeypatch.setattr(db, "DB_PATH", db_path)
    # connect()'s default path was bound at import: patch it too.
    monkeypatch.setattr(db, "connect",
                        lambda path=db_path: sqlite3.connect(path))
    runner = CliRunner()
    return lambda *args: runner.invoke(cli.app, list(args))
