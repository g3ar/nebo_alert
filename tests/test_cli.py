"""Tests of the command line (cli.py): without a terminal (plain printing,
no questions) and as if in one, with the picker answering from a list.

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
import io
from types import SimpleNamespace

import pytest
import requests
from rich.console import Console
from typer.testing import CliRunner

from app import cli, db, search


def test_cli_locate(run):
    """A multi-word name needs no quotes; the full tree is printed."""
    result = run("locate", "krasnyi", "lyman")
    assert result.exit_code == 0
    assert "alias: krasnyi lyman" in result.output
    assert "Oak community" in result.output


def test_cli_locate_errors(run):
    """Not found, or no name without a terminal: exit code 1."""
    assert run("locate", "qqq").exit_code == 1
    assert run("locate").exit_code == 1


def test_cli_distance(run):
    """Two names, one settlement each: the distance in km."""
    result = run("distance", "lyman, south", "mykol, beta")
    assert result.exit_code == 0
    assert result.output.strip().endswith("km")


def test_cli_distance_ambiguous(run):
    """Several matches without a terminal: candidates and exit code 1."""
    result = run("distance", "mykol", "lyman, south")
    assert result.exit_code == 1
    assert "ambiguous" in result.output


def test_cli_no_database(monkeypatch, tmp_path):
    """Without a database every command says to run init."""
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "none.db"))
    result = CliRunner().invoke(cli.app, ["locate", "x"])
    assert result.exit_code == 1
    assert "nebo_alert init" in result.output


def test_cli_init(monkeypatch, tmp_path):
    """init leaves an existing database alone; a download that fails
    for good exits with 1 and says that init resumes."""
    path = tmp_path / "nebo_alert.db"
    monkeypatch.setattr(db, "DB_PATH", str(path))
    built = []
    monkeypatch.setattr(cli.gazetteer, "build",
                        lambda p, keep: built.append((p, keep)))
    result = CliRunner().invoke(cli.app, ["init", "--keep-map"])
    assert result.exit_code == 0 and built == [(str(path), True)]
    path.write_bytes(b"")
    result = CliRunner().invoke(cli.app, ["init"])
    assert result.exit_code == 0 and "database exists" in result.output
    assert len(built) == 1
    path.unlink()

    def fail(*_):
        raise requests.ConnectionError("down")
    monkeypatch.setattr(cli.gazetteer, "build", fail)
    result = CliRunner().invoke(cli.app, ["init"])
    assert result.exit_code == 1 and "resumes" in result.output


@pytest.fixture(name="terminal")
def fixture_terminal(monkeypatch, run):
    """The command line as if in a terminal of `height` lines, with the
    picker answering from a list (None = the user quit). Returns
    (run, picks, the console's output buffer)."""
    picks, asked = [], []
    out = io.StringIO()
    monkeypatch.setattr(cli, "console", Console(
        file=out, force_terminal=True, color_system=None, width=120,
        height=40))

    def pick(_conn, query):
        asked.append(query)
        return picks.pop(0)
    monkeypatch.setattr(cli.picker, "pick", pick)
    return SimpleNamespace(run=run, picks=picks, asked=asked, out=out)


def test_cli_locate_terminal(terminal, conn):
    """In a terminal a tree that fits is printed; one that doesn't (or
    no name) opens the picker; quitting it exits with 1."""
    assert terminal.run("locate", "mykol").exit_code == 0
    assert "Oak community" in terminal.out.getvalue()
    assert not terminal.asked
    lyman = search.search(conn, "lyman", ["south"])[0][0]
    terminal.picks.append(lyman)
    assert terminal.run("locate").exit_code == 0
    assert terminal.asked == [""]
    terminal.picks.append(None)
    assert terminal.run("locate").exit_code == 1


def test_cli_resolve_terminal(terminal, conn):
    """An ambiguous or unknown name in a terminal: the user picks."""
    lyman = search.search(conn, "lyman", ["south"])[0][0]
    terminal.picks.extend([lyman, lyman])
    result = terminal.run("distance", "mykol", "qqq")
    assert result.exit_code == 0 and terminal.asked == ["mykol", "qqq"]
    assert terminal.out.getvalue().strip().endswith("0.0 km")


def test_cli_watch(run, monkeypatch):
    """watch resolves the settlement, then starts watching it."""
    started = []
    monkeypatch.setattr(cli.watching, "run",
                        lambda path, home: started.append((path, home)))
    result = run("watch", "lyman", ",", "south")
    assert result.exit_code == 0 and "Lyman" in result.output
    assert started[0][0] == db.DB_PATH and started[0][1].name == "Lyman"
    assert run("watch").exit_code == 1  # no terminal: NAME is required


def test_cli_heatmap(run, monkeypatch):
    """heatmap collects, stops the pollers and prints the cities, or
    says it is quiet."""
    stop = cli.watching.threading.Event()
    monkeypatch.setattr(cli.watching, "start", lambda path: (stop, {}))
    monkeypatch.setattr(cli.heat, "collect", lambda *args: None)
    result = run("heatmap", "--minutes", "0")
    assert result.exit_code == 0 and "quiet" in result.output
    assert stop.is_set()
    monkeypatch.setattr(cli.heat, "hottest", lambda conn, now, top: [
        cli.heat.Hot(search.Match(1, "Lyman", "city", 49.0, 37.0, 4,
                                  None), 2, 5, 300)])
    result = run("heatmap", "--top", "3")
    assert result.exit_code == 0 and "Lyman" in result.output
