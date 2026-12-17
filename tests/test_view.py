"""Tests of the live screen (view.py): row colours, the bell, positions
by the nearest settlement, the table.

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
import pytest

from app import motion, search, view, watch
from tests.common import T0, drone, make_tracker, text_of


def seen(tid, eta, age=60, way=None):
    """A Seen threat with only what the bell and colours look at; its
    course way is "to you" if it reaches home, "passing" otherwise."""
    way = way or ("to you" if eta is not None else "passing")
    m = motion.Motion(0, 50, 185, 180, way, None, None)
    return view.Seen(tid, m, "drone", age, age, 50.0, 30.0, eta)


def test_row_style():
    """One style per row, the first rule that fits."""
    assert view.row_style(seen(1, view.RED_S)) == "bold red"
    assert view.row_style(seen(1, view.RED_S + 1)) == "bold"
    assert view.row_style(seen(1, 600, age=view.STALE_S + 1)) == "bold"
    assert view.row_style(seen(1, None)) is None
    assert view.row_style(seen(1, None, age=view.STALE_S + 1)) == "dim"
    # Passing near, not overhead: bright all the same.
    assert view.row_style(seen(1, None, age=view.STALE_S + 1,
                               way="near")) == "bold"


def test_course_and_speed_cells():
    """A threat passing near says how near and when; with a heading
    alone the speed is the typical one, and with no heading there is
    none."""
    m = motion.Motion(0, 150, None, 220, "near", None, None, 3000)
    t = view.Seen(1, m, "drone", 60, 60, 50.0, 30.0, None)
    assert view.course(t) == "\u2199 96 km off"
    assert view.speed(t) == "\u2248185 km/h"
    # Passing near: when it passes closest, but no red for it.
    assert view.eta(t) == "~49m" and view.row_style(t) == "bold"
    assert view.course(t._replace(age=3000)) == "\u2199 passed"
    assert view.eta(t._replace(age=3000)) == "-"
    still = t._replace(motion=m.__class__(0, 150, None, None, None,
                                          None, None))
    assert view.course(still) == "?" and view.speed(still) == "-"


def test_bell():
    """A beep as a threat first comes within BELL_S; once per threat;
    none within QUIET_S of the last, and a threat that came close in
    that pause stays silent after it."""
    bell = view.Bell()
    assert not bell.due([seen(1, view.BELL_S + 1)], T0)
    assert bell.due([seen(1, view.BELL_S)], T0)
    assert not bell.due([seen(1, 60)], T0 + 5)          # once a threat
    assert not bell.due([seen(2, 60)], T0 + 60)         # in the pause
    assert not bell.due([seen(2, 30)], T0 + view.QUIET_S)
    assert bell.due([seen(3, 60)], T0 + view.QUIET_S)


def test_nearest(conn):
    """The nearest settlement and its district (or region)."""
    nearest = search.Nearest(conn)
    m, km = nearest.find(50.02, 30.0)
    assert nearest.label(m) == "Mykolaivka, North district, Alpha region"
    assert nearest.label(m, region=False) == "Mykolaivka, North district"
    assert km == pytest.approx(2.2, abs=0.1)
    m, _ = nearest.find(48.0, 35.3)
    assert nearest.label(m) == "Mykolaivka, Beta region"  # no district
    assert nearest.label(m, region=False) == "Mykolaivka, Beta region"
    assert nearest.find(44.0, 25.0) is None  # nothing within 2 degrees
    text = view.location(nearest, 48.0, 35.3)
    assert text == "22 km E of Mykolaivka, Beta region"
    # A region named as its city (Kyiv): the bare name.
    nearest.areas[m.area_id] = ("Mykolaivka", None)
    assert nearest.label(m) == "Mykolaivka"


def test_screen(conn):
    """Home in the frame, nearest first, far ones left out, rows fitted
    to the height, the sources in the bottom border."""
    tr = make_tracker(conn)
    tr.add("s", [drone("far", T0, 50.0, 36.0), drone("b", T0, 50.0, 30.5),
                 drone("a", T0, 50.0, 30.2), drone("c", T0, 50.0, 31.0)],
           T0)
    home = search.search(conn, "mykolaivka", ["oak"])[0][0]
    status = {"s": watch.Status("example.org", ok_at=T0)}
    screen = view.Screen(conn, home)
    text = text_of(screen.draw(status, T0 + 60, (120, 8),
                               screen.threats(T0 + 60)))
    lines = text.splitlines()
    assert len(lines) == 8 and all(len(x) == 120 for x in lines)
    assert "Mykolaivka, North district" in lines[0]
    assert "3 threats within 300 km, none coming" in lines[1]
    assert "example.org \u2713 1m" in lines[-1]
    assert text.index("14 km") < text.index("36 km")
    assert "72 km" not in text and "1 more within 300 km" in text
    # The nearest is the Mykolaivka of Elm community, NW of the threat.
    assert "13 km SE of Mykolaivka, North district, Alpha region" in text


def test_ago_and_eta():
    """Short ages, and the eta cell: "now" when there, "-" never."""
    assert [view.ago(s) for s in (-3, 40, 360, 7300)] == \
        ["0s", "40s", "6m", "2h"]
    assert [view.eta(seen(1, s)) for s in (None, 0, 240)] == \
        ["-", "now", "4m"]


def test_footer():
    """Per source: its error, or waiting, or when it answered."""
    status = {
        "a": watch.Status("a.example", error="ConnectionError"),
        "b": watch.Status("b.example"),
        "c": watch.Status("c.example", ok_at=T0 - 40, new=7),
    }
    assert view.footer(status, T0).plain == (
        "a.example \u2717 ConnectionError \u00b7 b.example waiting "
        "\u00b7 c.example \u2713 40s")


def test_headline():
    """Quiet; threats around; coming, and how soon the first; red when
    the first is within RED_S; coming, but none reaching home."""
    assert "quiet" in view.headline([]).plain
    assert view.headline([seen(1, None)]).plain == \
        "1 threats within 300 km, none coming"
    line = view.headline([seen(1, 600), seen(2, 400), seen(3, None)])
    assert "2 coming \u2014 first in 6m" in line.plain
    assert "red" not in str(line.style)
    assert "red" in str(view.headline([seen(1, view.RED_S)]).style)
    assert "first is here" in view.headline([seen(1, 0)]).plain
    line = view.headline([seen(1, None, way="near"), seen(2, None)])
    assert line.plain == " \u25b2 1 coming "


def test_location_at_and_nowhere(conn):
    """Right at a settlement: just its name; nothing near: "-"."""
    nearest = search.Nearest(conn)
    assert view.location(nearest, 50.0, 30.0) == \
        "Mykolaivka, North district, Alpha region"
    assert view.location(nearest, 44.0, 25.0) == "-"


def test_screen_empty_and_course(conn):
    """No threats: says so, alone in the middle of the frame; a threat
    with a heading shows its course."""
    home = search.search(conn, "mykolaivka", ["oak"])[0][0]
    screen = view.Screen(conn, home)
    status = {"s": watch.Status("example.org", ok_at=T0)}
    text = text_of(screen.draw(status, T0, (100, 21), screen.threats(T0)))
    lines = text.splitlines()
    assert "quiet" in lines[10] and "location" not in text
    # ~143 km east, flying NNW: closing in, but passing ~140 km off.
    make_tracker(conn).add("s", [drone("a", T0, 50.0, 32.0, heading=350)],
                           T0)
    text = text_of(screen.draw(status, T0, (100, 20), screen.threats(T0)))
    assert "\u2191 passing" in text
    assert "\u2248185 km/h" in text  # heading alone: the typical speed


def test_screen_hides_old_news(conn):
    """A threat with no news for HIDE_S is off the screen; one still
    shown measures its motion over observations older than HIDE_S."""
    home = search.search(conn, "mykolaivka", ["oak"])[0][0]
    screen = view.Screen(conn, home)
    tr = make_tracker(conn)
    tr.add("s", [drone("old", T0, 50.0, 31.0)], T0)
    # Flies east 3 km a minute over 8 min: half of it before HIDE_S.
    tr.add("s", [drone("new", T0 + 60 * i, 50.0, 30.2 + 0.042 * i)
                 for i in range(9)], T0 + 480)
    found = screen.threats(T0 + 480)
    assert len(found) == 1
    assert found[0].motion.speed == pytest.approx(180, rel=0.05)


def test_screen_repeated_spot(conn):
    """A source repeating one spot for HOLD_S: holding, whatever heading
    it repeats, and "now" while it does so within REACH_KM of home. One
    unreported for HIDE_S is gone, even if its line brings it home."""
    home = search.search(conn, "mykolaivka", ["oak"])[0][0]
    screen = view.Screen(conn, home)
    tr = make_tracker(conn)
    # 100 km east of home, flying west at 185 km/h: home in ~29 min.
    tr.add("s", [drone("a", T0, 50.0, 31.4, heading=270)], T0)
    for i in range(5):  # one poll a minute, the same spots each time
        tr.add("s", [drone("b", T0 + 60 * i, 50.3, 30.0, heading=180),
                     drone("c", T0 + 60 * i, 50.0, 30.05, heading=270)],
               T0 + 60 * i)
    found = screen.threats(T0 + view.HIDE_S + 60)
    assert [(view.course(t), t.eta) for t in found] == \
        [("holding", 0), ("holding", None)]
    assert found[0].age == view.HIDE_S + 60 and found[0].heard == 120
    assert view.row_style(found[0]) == "bold red"
    # The spots are stored once each: repeats are no observations.
    assert conn.execute("SELECT count(*) FROM observations").fetchone() \
        == (3,)
