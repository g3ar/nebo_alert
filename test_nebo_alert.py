"""Tests of nebo_alert: run them with `pipenv run test`.

They cover what exists so far, the gazetteer: building the database,
search, the result tree, the command line and the interactive picker,
plus the shared helpers (distances, name normalization, retries).
Polling the threat sources is tested on small responses shaped like
the real ones, with the network replaced; tracking and alerts get
their tests when they are built.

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
from types import SimpleNamespace

import pytest
import requests
from rich.console import Console
from typer.testing import CliRunner

from app import (cli, db, geo, motion, net, osm, picker, search, tracker,
                 tree, view, watch)
from app.sources import Mapa, Neptun, Point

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

# Area code prefix -> admin code of its centre, as osm.read_pbf()
# returns them; the last one points at the unknown code, which is not
# written, so that community stays without a centre.
CENTRES = {
    "UA01": "UA0102001001",
    "UA0102001": "UA0102001002",
    "UA0102003": "UA9900000001",
}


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
    by_level = db.write(str(tmp_path / "x.db"), AREAS, PLACES, {})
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


def test_area_centres(conn):
    """centre_id points at the centre settlement, NULL if unknown."""
    rows = dict(conn.execute(
        "SELECT a.name, s.name FROM areas a "
        "LEFT JOIN settlements s ON s.id = a.center_id"))
    assert rows["Alpha region"] == "Mykolaivka"
    assert rows["Oak community"] == "Krasnyi Lyman"
    assert rows["Elm community"] is None
    assert rows["Beta region"] is None


# A tiny map in OPL, the text form of OSM data that pyosmium reads like
# a .pbf. Node 1 has a code; node 2 has none but is the centre of a
# district and of its region, so it is kept and goes to the district;
# node 3 has no code and is nobody's centre, so it is skipped. Spaces
# in tag values are written as %20%; a backslash at the end of a line
# joins it with the next one, as OPL wants one object per line.
OPL = """\
n1 v1 x30.0 y50.0 Tplace=town,name=Oakton,katotth=UA0102001001
n2 v1 x31.0 y51.0 Tplace=city,name=Capital
n3 v1 x32.0 y52.0 Tplace=village,name=Nowhere
r1 v1 Mn2@admin_centre Tboundary=administrative,admin_level=4,\
katotth=UA01000000000000011,name=Alpha%20%region
r2 v1 Mn2@admin_centre Tboundary=administrative,admin_level=6,\
katotth=UA01020000000000022,name=North%20%district
r3 v1 Mn1@admin_centre Tboundary=administrative,admin_level=7,\
katotth=UA01020010000000033,name=Oak%20%community
"""


def test_read_pbf_centres(tmp_path):
    """Centres are found; a code-less centre is kept in the deepest
    area it is the centre of; other code-less settlements are skipped.
    """
    path = tmp_path / "tiny.opl"
    path.write_text(OPL)
    m = osm.read_pbf(str(path))
    assert m.areas == {"UA01": "Alpha region", "UA0102": "North district",
                       "UA0102001": "Oak community"}
    assert m.rescued == ["Capital"]
    assert m.skipped == {"no_code": 1, "dup_code": 0}
    assert m.centres == {"UA01": "UA01020000000000022",
                         "UA0102": "UA01020000000000022",
                         "UA0102001": "UA0102001001"}
    by_level = db.write(str(tmp_path / "x.db"), m.areas, m.places,
                        m.centres)
    assert by_level[6] == [("Capital", "UA01020000000000022")]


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


# --- threat sources and watching ----------------------------------------

# Shaped like NEPTUN's /api/v1/threats: a drone with a trail, a
# region-only missile (no point: placed at the region's centre), a
# region-only one for a region we don't know (dropped), a resolved
# threat, a reconnaissance drone (not watched) and an unknown type.
NEPTUN = {"threats": [
    {"id": "trk_1", "type": "uav", "status": "active",
     "lat": 50.2, "lon": 30.2, "heading": 90.0,
     "updatedAt": "2026-12-17T04:00:20Z",
     "trail": [{"lat": 50.0, "lon": 30.0, "t": "2026-12-17T04:00:00Z"},
               {"lat": 50.1, "lon": 30.1, "t": "2026-12-17T04:00:10Z"}]},
    {"id": "trk_2", "type": "missile", "status": "active",
     "areaOnly": True, "region": "Alpha  Region", "lat": 1, "lon": 1,
     "updatedAt": "2026-12-17T04:00:00Z"},
    {"id": "trk_3", "type": "missile", "status": "active",
     "areaOnly": True, "region": "Nowhere", "lat": 1, "lon": 1,
     "updatedAt": "2026-12-17T04:00:00Z"},
    {"id": "trk_4", "type": "uav", "status": "resolved", "lat": 1,
     "lon": 1, "updatedAt": "2026-12-17T04:00:00Z"},
    {"id": "trk_5", "type": "recon", "status": "active", "lat": 1,
     "lon": 1, "updatedAt": "2026-12-17T04:00:00Z"},
    {"id": "trk_6", "type": "laser", "status": "active", "lat": 1,
     "lon": 1, "updatedAt": "2026-12-17T04:00:00Z"},
]}
T0 = 1797480000  # 2026-12-17T04:00:00Z

# Shaped like mapa.ua's /api/v1/current: an active jet drone, a lost
# one and an FPV drone (not watched).
MAPA = {"objects": [
    {"id": 7, "kind": "drone_jet", "status": "active", "lat": 49.0,
     "lon": 36.0, "heading": 200, "last_seen": T0,
     "trail": [[35.0, 50.0, T0 - 60], [36.0, 49.0, T0]]},
    {"id": 8, "kind": "drone_jet", "status": "lost", "lat": 1, "lon": 1,
     "heading": 0, "last_seen": T0},
    {"id": 9, "kind": "drone_fpv", "status": "active", "lat": 1,
     "lon": 1, "heading": 0, "last_seen": T0},
]}


def test_region_centres(conn):
    """Regions with a known centre, by normalized name."""
    assert db.area_centres(conn) == {"alpha region": (50.0, 30.0)}


def test_parse_neptun(conn):
    """Trail and current position; region-only at the centre; the
    rest dropped; unknown types reported."""
    source = Neptun(db.area_centres(conn))
    assert source.parse(NEPTUN) == [
        Point("trk_1", "drone", T0, 50.0, 30.0, None),
        Point("trk_1", "drone", T0 + 10, 50.1, 30.1, None),
        Point("trk_1", "drone", T0 + 20, 50.2, 30.2, 90.0),
        Point("trk_2", "cruise", T0, 50.0, 30.0, None),
        Point("trk_6", "unknown", T0, 1, 1, None),
    ]
    assert source.warned == {"laser"}


def test_parse_mapa():
    """Only active watched targets, only the current position."""
    source = Mapa({})
    assert source.parse(MAPA) == [Point("7", "jet_drone", T0, 49.0, 36.0,
                                        200)]
    assert source.warned == set()


def make_tracker(conn, now=T0):
    """A tracker on the small database."""
    return tracker.Tracker(conn, now)


def drone(sid, t, lat, lon, **kw):
    """A source point of a drone; heading= and type_= are optional."""
    return Point(sid, kw.get("type_", "drone"), t, lat, lon,
                 kw.get("heading"))


def test_tracker_rejects_bad_points(conn):
    """Outside the map, too old, from the future, impossible jumps."""
    tr = make_tracker(conn)
    new, rejected = tr.add("s", [
        drone("a", T0, 10.0, 30.0),                       # outside
        drone("b", T0 - tracker.MAX_AGE_S - 1, 50, 30),   # too old
        drone("c", T0 + 600, 50, 30),                     # future
        drone("d", T0, 50.0, 30.0),
        drone("d", T0 + 60, 52.0, 30.0),  # 220 km in a minute
        drone("d", T0 + 120, 50.1, 30.0),
    ], T0 + 120)
    assert new == 2
    assert rejected == {"outside the map": 1, "too old": 1,
                        "in the future": 1, "impossible jump": 1}


def test_tracker_skips_repeats(conn):
    """A source repeats its picture: stored once, rejections counted
    once."""
    tr = make_tracker(conn)
    batch = [drone("a", T0, 50.0, 30.0), drone("b", T0, 10.0, 30.0)]
    assert tr.add("s", batch, T0 + 5) == (1, {"outside the map": 1})
    assert tr.add("s", batch, T0 + 35) == (0, {})
    assert conn.execute("SELECT COUNT(*) FROM points").fetchone() == (1,)


def test_tracker_matches_sources(conn):
    """Another source's report nearby joins the target and refines its
    type; a far one, or a crossing heading, is a target of its own."""
    tr = make_tracker(conn)
    tr.add("neptun", [drone("n1", T0, 50.0, 30.0, heading=90)], T0)
    tr.add("mapa", [drone("m1", T0 + 30, 50.05, 30.05, heading=100,
                          type_="jet_drone"),
                    drone("m2", T0 + 30, 49.0, 30.0),
                    drone("m3", T0 + 30, 50.0, 30.01, heading=270)], T0 + 30)
    rows = conn.execute(
        "SELECT p.source_id, t.id, t.type FROM points p "
        "JOIN targets t ON t.id = p.target_id ORDER BY p.source_id"
        ).fetchall()
    ids = {sid: tid for sid, tid, _ in rows}
    assert ids["n1"] == ids["m1"]
    assert len({ids["n1"], ids["m2"], ids["m3"]}) == 3
    assert dict((sid, t) for sid, _, t in rows)["n1"] == "jet_drone"


def test_tracker_restart(conn):
    """A new tracker (after a restart) attaches the same source id to
    the same target and skips what was already stored."""
    make_tracker(conn).add("s", [drone("a", T0, 50.0, 30.0)], T0)
    tr = make_tracker(conn, T0 + 60)
    assert tr.add("s", [drone("a", T0, 50.0, 30.0),
                        drone("a", T0 + 60, 50.01, 30.0)], T0 + 60) == \
        (1, {})
    assert conn.execute("SELECT COUNT(DISTINCT target_id), COUNT(*) "
                        "FROM points").fetchone() == (1, 2)


def test_tracker_prunes_after_a_day(conn):
    """A target goes a day after its last point, with its points."""
    tr = make_tracker(conn)
    tr.add("s", [drone("a", T0, 50.0, 30.0), drone("a", T0 + 9, 50, 30)],
           T0 + 10)
    tr.add("s", [], T0 + 9 + db.KEEP_S)
    assert conn.execute("SELECT COUNT(*) FROM targets").fetchone() == (1,)
    tr.add("s", [], T0 + 10 + db.KEEP_S)
    assert conn.execute("SELECT COUNT(*) FROM targets").fetchone() == (0,)
    assert conn.execute("SELECT COUNT(*) FROM points").fetchone() == (0,)


def test_motion_regression():
    """Points flying east at ~450 km/h towards home, west of it."""
    rows = [(T0 + i * 60, 50.0, 29.0 + i * 0.0975, None)
            for i in range(5)]  # 0.0975 deg of longitude ~ 7 km here
    m = motion.motion(50.0, 30.0, rows)
    assert m.speed == pytest.approx(419, abs=5)
    assert m.heading == pytest.approx(90, abs=1)
    assert m.course == "to you"
    assert m.enter == pytest.approx(33.6 / 419 * 3600, rel=0.03)
    assert m.distance == pytest.approx(43.6, abs=1)


def test_motion_single_point_and_still():
    """One point: the source's heading decides; a scatter around one
    place has neither speed nor heading."""
    m = motion.motion(50.0, 30.0, [(T0, 50.0, 29.0, 270.0)])
    assert m.speed is None and m.course == "away"
    rows = [(T0, 50.0, 29.0, None), (T0 + 600, 50.0, 29.001, None)]
    m = motion.motion(50.0, 30.0, rows)
    assert m.speed is None and m.heading is None and m.course is None


def test_course():
    """A target 50 km north of home: flying S reaches it, and so does a
    heading that still passes within REACH_KM; E is past it, N away."""
    assert motion.course(0, 50, 180) == "to you"
    assert motion.course(0, 50, 190) == "to you"   # passes ~8.7 km off
    assert motion.course(0, 50, 200) == "passing"  # ~17 km off
    assert motion.course(0, 50, 100) == "passing"
    assert motion.course(0, 50, 10) == "away"
    assert motion.course(0, 5, 0) == "to you"  # inside, flying out
    assert motion.course(0, 50, None) is None


def test_reach():
    """Where along its heading a target enters and leaves the circle."""
    assert motion.reach(0, 50, 180) == pytest.approx((40, 60))
    assert motion.reach(0, 5, 0) == pytest.approx((0, 5))
    assert motion.reach(0, 50, 0) is None   # flying away
    assert motion.reach(0, 50, 90) is None  # misses


def test_arrival():
    """A drone 50 km north flying S, heading only: typical speed; the
    time left shrinks with the age of the news and ends when it's past
    or too old to guess."""
    m = motion.motion(50.0, 30.0, [(T0, 50.4497, 30.0, 180.0)], "drone")
    assert m.speed is None and m.course == "to you"
    assert m.enter == pytest.approx(40 / 185 * 3600, rel=0.01)  # ~13 min
    assert motion.arrival(m, 60) == pytest.approx(m.enter - 60)
    assert motion.arrival(m, motion.GUESS_S + 1) is None
    m = motion.motion(50.0, 30.0, [(T0, 50.4497, 30.0, 180.0)], "unknown")
    assert m.course == "to you" and m.enter is None  # no speed to guess
    near = motion.Motion(0, 5, 185, 180, "to you", 0, 300)
    assert motion.arrival(near, 60) == 0           # there already
    assert motion.arrival(near, 300) is None       # gone past by now


def seen(tid, eta, age=60):
    """A Seen target with only what the bell and colours look at."""
    m = motion.Motion(0, 50, 185, 180, "to you", None, None)
    return view.Seen(tid, m, "drone", age, 50.0, 30.0, eta)


def test_row_style():
    """One style per row, the first rule that fits."""
    assert view.row_style(seen(1, view.RED_S)) == "bold red"
    assert view.row_style(seen(1, view.RED_S + 1)) == "bold"
    assert view.row_style(seen(1, 600, age=view.STALE_S + 1)) == "bold"
    assert view.row_style(seen(1, None)) is None
    assert view.row_style(seen(1, None, age=view.STALE_S + 1)) == "dim"


def test_bell():
    """A beep as a target first comes within BELL_S; once per target;
    none within QUIET_S of the last, and a target that came close in
    that pause stays silent after it."""
    bell = view.Bell()
    assert not bell.due([seen(1, view.BELL_S + 1)], T0)
    assert bell.due([seen(1, view.BELL_S)], T0)
    assert not bell.due([seen(1, 60)], T0 + 5)          # once a target
    assert not bell.due([seen(2, 60)], T0 + 60)         # in the pause
    assert not bell.due([seen(2, 30)], T0 + view.QUIET_S)
    assert bell.due([seen(3, 60)], T0 + view.QUIET_S)


def test_nearest(conn):
    """The nearest settlement and its district (or region)."""
    nearest = search.Nearest(conn)
    m, km = nearest.find(50.02, 30.0)
    assert (m.name, nearest.district(m)) == ("Mykolaivka", "North district")
    assert km == pytest.approx(2.2, abs=0.1)
    m, _ = nearest.find(48.0, 35.3)
    assert nearest.district(m) == "Beta region"
    assert nearest.find(44.0, 25.0) is None  # nothing within 2 degrees
    text = view.position(nearest, 48.0, 35.3)
    assert text == "22 km E of Mykolaivka, Beta region"


def test_screen(conn):
    """Nearest first, far ones left out, rows fitted to the height."""
    tr = make_tracker(conn)
    tr.add("s", [drone("far", T0, 50.0, 36.0), drone("b", T0, 50.0, 30.5),
                 drone("a", T0, 50.0, 30.2), drone("c", T0, 50.0, 31.0)],
           T0)
    home = search.search(conn, "mykolaivka", ["oak"])[0][0]
    status = {"s": watch.Status("example.org", ok_at=T0)}
    screen = view.Screen(conn, home)
    text = text_of(screen.draw(status, T0 + 60, 8, screen.targets(T0 + 60)))
    assert "example.org ok 1m ago" in text
    assert text.index("14 km") < text.index("36 km")
    assert "72 km" not in text and "1 more within 300 km" in text
    # The nearest is the Mykolaivka of Elm community, NW of the target.
    assert "13 km SE of Mykolaivka, North district" in text


def flaky_source(answers, stop):
    """A source whose answers are given in advance: a list of points,
    or an exception to raise; the last answer stops the poller."""
    answers = iter(answers)

    def points():
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        stop.set()
        return answer
    return SimpleNamespace(name="flaky", host="flaky.example",
                           points=points)


def test_poll_survives_errors(monkeypatch):
    """A dead source or a garbled answer doesn't stop the poller."""
    monkeypatch.setattr(watch, "INTERVAL_S", 0)
    stop, inbox = watch.threading.Event(), watch.queue.Queue()
    status = watch.Status("flaky.example")
    source = flaky_source([requests.ConnectionError("down"),
                           KeyError("id"), []], stop)
    watch.poll(source, inbox, status, stop)
    assert inbox.get_nowait()[:2] == ("flaky", [])
    assert status.error is None and status.ok_at


def test_cli_watch(run, monkeypatch):
    """watch resolves the settlement, then starts watching it."""
    started = []
    monkeypatch.setattr(cli.watching, "run",
                        lambda path, home: started.append((path, home)))
    result = run("watch", "lyman", ",", "south")
    assert result.exit_code == 0 and "Lyman" in result.output
    assert started[0][0] == db.DB_PATH and started[0][1].name == "Lyman"
    assert run("watch").exit_code == 1  # no terminal: NAME is required
