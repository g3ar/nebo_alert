"""Tests of tracker.py: checking observations and matching them to our threats
across sources, restarts, pruning.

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
from app import db, tracker
from tests.common import T0, drone, make_tracker


def test_tracker_rejects_bad_observations(conn):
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
    assert conn.execute("SELECT COUNT(*) FROM observations").fetchone() == (1,)


def test_tracker_repeated_spot(conn):
    """A source re-dating the spot it gave last time: no observation is
    stored, the threat's last_seen moves on, and another source still
    joins it long after its spot was first given."""
    tr = make_tracker(conn)
    for i in range(6):  # the same spot, re-dated every minute
        tr.add("neptun", [drone("n1", T0 + 60 * i, 50.0, 30.0)],
               T0 + 60 * i)
    tr.add("mapa", [drone("m1", T0 + 330, 50.01, 30.0)], T0 + 330)
    assert conn.execute(
        "SELECT source, observed_at FROM observations").fetchall() == \
        [("neptun", T0), ("mapa", T0 + 330)]
    assert conn.execute("SELECT id, last_seen FROM threats").fetchall() == \
        [(1, T0 + 330)]
    # Moved: stored again.
    tr.add("neptun", [drone("n1", T0 + 360, 50.02, 30.0)], T0 + 360)
    assert conn.execute("SELECT COUNT(*) FROM observations").fetchone() \
        == (3,)


def source_ids(conn):
    """{source id: (our threat id, its type)} of all stored observations."""
    return {sid: (tid, t) for sid, tid, t in conn.execute(
        "SELECT p.source_id, t.id, t.type FROM observations p "
        "JOIN threats t ON t.id = p.threat_id")}


def test_tracker_matches_sources(conn):
    """Another source's report nearby joins the threat and refines its
    type; a far one is a threat of its own."""
    tr = make_tracker(conn)
    tr.add("neptun", [drone("n1", T0, 50.0, 30.0, heading=90)], T0)
    tr.add("mapa", [drone("m1", T0 + 30, 50.05, 30.05, heading=100,
                          type_="jet_drone"),
                    drone("m2", T0 + 30, 49.0, 30.0)], T0 + 30)
    ids = source_ids(conn)
    assert ids["n1"] == ids["m1"] and ids["n1"][1] == "jet_drone"
    assert ids["m2"][0] != ids["n1"][0]


def test_tracker_keeps_apart(conn):
    """Close by but not one threat: a crossing heading, or a type that
    can't be it."""
    tr = make_tracker(conn)
    tr.add("neptun", [drone("n1", T0, 50.0, 30.0, heading=90)], T0)
    tr.add("mapa", [drone("m1", T0 + 30, 50.0, 30.01, heading=270),
                    drone("m2", T0 + 30, 50.0, 30.01, type_="cruise")],
           T0 + 30)
    ids = source_ids(conn)
    assert len({ids[s][0] for s in ("n1", "m1", "m2")}) == 3


def test_tracker_one_id_per_source(conn):
    """A second id from the source that already reports the threat is
    another threat (two drones flying together), unless that source
    has been silent about it for MATCH_S."""
    tr = make_tracker(conn)
    tr.add("neptun", [drone("n1", T0, 50.0, 30.0)], T0)
    tr.add("neptun", [drone("n2", T0 + 30, 50.0, 30.01)], T0 + 30)
    # Elsewhere: neptun loses n3, mapa keeps the threat, neptun finds
    # it again under a new id.
    tr.add("neptun", [drone("n3", T0, 51.0, 30.0)], T0)
    tr.add("mapa", [drone("m1", T0 + 100, 51.0, 30.01)], T0 + 100)
    later = T0 + tracker.MATCH_S + 5
    tr.add("neptun", [drone("n4", later, 51.0, 30.02)], later)
    ids = source_ids(conn)
    assert ids["n1"][0] != ids["n2"][0]
    assert ids["n3"][0] == ids["m1"][0] == ids["n4"][0]


def test_tracker_ballistic_not_speed_checked(conn):
    """Ballistic missiles (and unknown types) may jump anywhere: their
    observations come placed at area centres, far apart."""
    tr = make_tracker(conn)
    new, rejected = tr.add("s", [
        drone("b", T0, 50.0, 30.0, type_="ballistic"),
        drone("b", T0 + 10, 46.0, 36.0, type_="ballistic")], T0 + 10)
    assert new == 2 and not rejected


def test_tracker_restart(conn):
    """A new tracker (after a restart) attaches the same source id to
    the same threat and skips what was already stored."""
    make_tracker(conn).add("s", [drone("a", T0, 50.0, 30.0)], T0)
    tr = make_tracker(conn, T0 + 60)
    assert tr.add("s", [drone("a", T0, 50.0, 30.0),
                        drone("a", T0 + 60, 50.01, 30.0)], T0 + 60) == \
        (1, {})
    assert conn.execute("SELECT COUNT(DISTINCT threat_id), COUNT(*) "
                        "FROM observations").fetchone() == (1, 2)


def test_tracker_prunes_after_a_day(conn):
    """A threat goes a day after its last observation, with all of them."""
    tr = make_tracker(conn)
    tr.add("s", [drone("a", T0, 50.0, 30.0), drone("a", T0 + 9, 50, 30)],
           T0 + 10)
    tr.add("s", [], T0 + 9 + db.KEEP_S)
    assert conn.execute("SELECT COUNT(*) FROM threats").fetchone() == (1,)
    tr.add("s", [], T0 + 10 + db.KEEP_S)
    assert conn.execute("SELECT COUNT(*) FROM threats").fetchone() == (0,)
    assert conn.execute("SELECT COUNT(*) FROM observations").fetchone() == (0,)
