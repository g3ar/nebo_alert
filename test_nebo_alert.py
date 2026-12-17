"""Tests of nebo_alert: run them with `pipenv run test`.

They cover what exists so far, the gazetteer: building the database,
search, the result tree, the command line and the interactive picker,
plus the shared helpers (distances, name normalization, retries).
Tracking and alerts get their tests when they are built.

The tests never touch the real database or the network: a tiny
database is written by db.write() itself into a temporary directory.
Its names are Latin on purpose (AGENTS.md: no Cyrillic literals in the
code); search and the tree do not care about the alphabet, and the one
test of Ukrainian sort order spells its letters as escapes.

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
import asyncio
import io
import sqlite3

import pytest
import requests
from rich.console import Console
from typer.testing import CliRunner

from app import cli, db, geo, net, picker, search, tree

# Admin code prefix -> name, as osm.read_pbf() returns them: two
# regions, two districts of the first, two communities of its north.
AREAS = {
    "UA01": "Alpha region",
    "UA0102": "North district",
    "UA0104": "South district",
    "UA0102001": "Oak community",
    "UA0102003": "Elm community",
    "UA05": "Beta region",
}

# (name, type, lat, lon, admin code, all names), as osm.read_pbf()
# returns them. Three settlements share a name and differ by
# community or region; one is linked only to a district, one only to a
# region (its district is not mapped), one has an unknown code.
PLACES = [
    ("Mykolaivka", "village", 50.0, 30.0, "UA0102001001", ["Mykolaivka"]),
    ("Mykolaivka", "village", 50.1, 30.1, "UA0102003001", ["Mykolaivka"]),
    ("Mykolaivka", "town", 48.0, 35.0, "UA0500000001", ["Mykolaivka"]),
    ("Lyman", "town", 49.0, 37.0, "UA0104000001",
     ["Lyman", "Krasnyi Lyman"]),
    ("Krasnyi Lyman", "village", 48.5, 37.5, "UA0102001002",
     ["Krasnyi-Lyman"]),
    ("Ghost", "hamlet", 0.0, 0.0, "UA9900000001", ["Ghost"]),
]


@pytest.fixture(name="db_path")
def fixture_db_path(tmp_path):
    """A small database written by db.write(); returns its path."""
    path = str(tmp_path / "nebo_alert.db")
    db.write(path, AREAS, PLACES)
    return path


@pytest.fixture(name="conn")
def fixture_conn(db_path):
    """An open connection to the small database."""
    conn = db.connect(db_path)
    yield conn
    conn.close()


def names_of(matches):
    """Sorted (name, type) pairs: matches come in no particular order."""
    return sorted((m.name, m.type) for m in matches)


def text_of(rich_tree):
    """A Rich tree as plain text, wide enough not to wrap."""
    out = Console(file=io.StringIO(), width=200, color_system=None)
    out.print(rich_tree)
    return out.file.getvalue()


# --- shared helpers -----------------------------------------------------

def test_haversine():
    """Kyiv - Lviv is about 469 km; the distance is symmetric."""
    kyiv, lviv = (50.4501, 30.5234), (49.8397, 24.0297)
    assert geo.haversine_km(*kyiv, *lviv) == pytest.approx(469, abs=2)
    assert geo.haversine_km(*lviv, *kyiv) == geo.haversine_km(*kyiv, *lviv)
    assert geo.haversine_km(*kyiv, *kyiv) == 0


def test_norm_name():
    """Case, apostrophes, hyphens and spaces do not matter."""
    assert db.norm_name("  Kam’yanka-Dniprovska ") == \
        "kam'yanka dniprovska"
    for apostrophe in "’ʼ‘`´'":
        assert db.norm_name(f"O{apostrophe}k") == "o'k"


def test_retries_double_up_to_128(monkeypatch):
    """Without progress the pauses go 1, 2 ... 128 s, then it gives up."""
    waits = []
    monkeypatch.setattr(net.time, "sleep", waits.append)

    def fail():
        raise requests.ConnectionError("down")

    with pytest.raises(requests.ConnectionError):
        net.with_retries("test", fail)
    assert waits == [1, 2, 4, 8, 16, 32, 64, 128]


def test_retries_restart_after_progress(monkeypatch):
    """A failed attempt that moved forward restarts the pauses at 1 s."""
    waits, done = [], [0]
    monkeypatch.setattr(net.time, "sleep", waits.append)

    def flaky():
        done[0] += 1
        if done[0] < 5:
            # Some bytes arrived before the break only on attempt 3.
            if done[0] == 3:
                done.append("bytes")
            raise requests.ConnectionError("broken")
        return "ok"

    assert net.with_retries("test", flaky, progress=lambda: len(done)) \
        == "ok"
    assert waits == [1, 2, 1, 2]


# --- the database -------------------------------------------------------

def test_write_links_to_deepest_level(tmp_path):
    """Community if known, else district, else region; unknown skipped."""
    by_level = db.write(str(tmp_path / "x.db"), AREAS, PLACES)
    assert {n: len(v) for n, v in by_level.items()} == \
        {9: 3, 6: 1, 4: 1, None: 1}
    assert by_level[None] == [("Ghost", "UA9900000001")]


def test_area_tree(conn):
    """Districts hang on regions, communities on districts."""
    areas = search.load_areas(conn)
    by_name = dict(areas.values())  # name -> parent id
    assert by_name["Alpha region"] is None
    assert areas[by_name["North district"]][0] == "Alpha region"
    assert areas[by_name["Oak community"]][0] == "North district"


# --- search -------------------------------------------------------------

def test_search_substring_any_case(conn):
    """Part of a name in any case finds every settlement with it."""
    matches, _ = search.search(conn, "KOLAI")
    assert names_of(matches) == [("Mykolaivka", "town"),
                                 ("Mykolaivka", "village"),
                                 ("Mykolaivka", "village")]


def test_search_empty_query(conn):
    """An empty query finds nothing rather than everything."""
    assert search.search(conn, "  ")[0] == []


def test_search_alias(conn):
    """An old name finds the settlement and is reported as the alias.

    The village whose official name matches is not an alias match, even
    though its stored variant is spelt with a hyphen.
    """
    matches, _ = search.search(conn, "krasnyi lyman")
    alias = {m.name: m.alias for m in matches}
    assert alias == {"Lyman": "krasnyi lyman", "Krasnyi Lyman": None}


def test_search_filters(conn):
    """Filters are parts of region, district or community names."""
    def found(*filters):
        return names_of(search.search(conn, "mykol", filters)[0])

    assert found("beta") == [("Mykolaivka", "town")]
    assert found("alpha", "elm") == [("Mykolaivka", "village")]
    assert found("alpha", "beta") == []
    assert len(found("", " ")) == 3  # empty filters are ignored


# --- the result tree ----------------------------------------------------

def test_tree_minimal_qualification(conn):
    """Single-option levels merge into one line; the rest branch."""
    root = tree.build(*search.search(conn, "mykol"))
    assert root.count == 3
    text = text_of(tree.render(root, tree.FULL))
    # Alpha has only North here: one line. North splits by community.
    assert "Alpha region › North district" in text
    assert "Elm community" in text and "Oak community" in text
    assert "Beta region" in text
    assert "Mykolaivka town  48.00000 35.00000" in text


def test_fit_depth(conn):
    """The tree opens as deep as fits; deeper branches collapse."""
    root = tree.build(*search.search(conn, "mykol"))
    assert tree.fit_depth(root, None) == tree.FULL
    assert tree.fit_depth(root, 100) == tree.FULL
    assert tree.fit_depth(root, 3) == 1
    text = text_of(tree.render(root, 1))
    assert "North district (2)" in text
    assert "Oak community" not in text


def test_ukrainian_alphabet_order():
    """ghe-upturn, ie, i and yi sort where the Ukrainian alphabet has them.

    Letters, as escapes: ge, ghe-upturn, de; ye, ie, zhe; y, i, yi, short
    i. Plain code point order would put the second of each group last.
    """
    letters = ["г", "ґ", "д", "е", "є", "ж",
               "и", "і", "ї", "й"]
    assert sorted(reversed(letters), key=tree.abc) == letters


# --- the command line (no terminal: plain printing) ---------------------

@pytest.fixture(name="run")
def fixture_run(monkeypatch, db_path):
    """Run a nebo_alert command against the small database."""
    monkeypatch.setattr(db, "DB_PATH", db_path)
    monkeypatch.setattr(db, "connect", lambda: sqlite3.connect(db_path))
    runner = CliRunner()
    return lambda *args: runner.invoke(cli.app, list(args))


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


# --- the interactive picker ---------------------------------------------

def drive(conn, text, *keys):
    """Run the picker headless, press keys; returns what it exited with."""
    async def go():
        app = picker.Picker(conn, text)
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.press(*keys)
            await pilot.pause()
        return app.return_value
    return asyncio.run(go())


def test_picker_type_and_enter(conn):
    """Typing narrows the search; Enter takes the only match."""
    match = drive(conn, "mykol", ",", "b", "e", "t", "a", "enter")
    assert (match.name, match.type) == ("Mykolaivka", "town")


def test_picker_walk_tree(conn):
    """Arrows walk the tree; Enter on a settlement picks it.

    Lines: Ukraine, Alpha region > North district, Elm community,
    Mykolaivka (in Elm) ...
    """
    match = drive(conn, "mykol", "down", "down", "down", "enter")
    assert (match.lat, match.lon) == (50.1, 30.1)


def test_picker_escape(conn):
    """Esc quits without a choice."""
    assert drive(conn, "mykol", "escape") is None
