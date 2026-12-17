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


def seen(tid, eta, age=60):
    """A Seen threat with only what the bell and colours look at."""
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
    text = text_of(screen.draw(status, T0 + 60, 8, screen.threats(T0 + 60)))
    assert "example.org ok 1m ago" in text
    assert text.index("14 km") < text.index("36 km")
    assert "72 km" not in text and "1 more within 300 km" in text
    # The nearest is the Mykolaivka of Elm community, NW of the threat.
    assert "13 km SE of Mykolaivka, North district" in text


def test_ago_and_eta():
    """Short ages, and the eta cell: "now" when there, "-" never."""
    assert [view.ago(s) for s in (-3, 40, 360, 7300)] == \
        ["0s", "40s", "6m", "2h"]
    assert [view.eta(s) for s in (None, 0, 240)] == ["-", "now", "4m"]


def test_header():
    """Per source: its error, or waiting, or when it answered and what
    was rejected."""
    status = {
        "a": watch.Status("a.example", error="ConnectionError"),
        "b": watch.Status("b.example"),
        "c": watch.Status("c.example", ok_at=T0 - 40, new=7),
    }
    status["c"].rejected.update({"too old": 2})
    text = text_of(view.Group(*view.header(status, T0)))
    assert "a.example x ConnectionError" in text
    assert "b.example waiting" in text
    assert "c.example ok 40s ago  7 observations, rejected: 2 too old" in text


def test_position_at_and_nowhere(conn):
    """Right at a settlement: just its name; nothing near: "-"."""
    nearest = search.Nearest(conn)
    assert view.position(nearest, 50.0, 30.0) == \
        "Mykolaivka, North district"
    assert view.position(nearest, 44.0, 25.0) == "-"


def test_screen_empty_and_course(conn):
    """No threats: says so; a threat with a heading shows its course."""
    home = search.search(conn, "mykolaivka", ["oak"])[0][0]
    screen = view.Screen(conn, home)
    status = {"s": watch.Status("example.org", ok_at=T0)}
    text = text_of(screen.draw(status, T0, 20, screen.threats(T0)))
    assert "no threats within 300 km" in text
    make_tracker(conn).add("s", [drone("a", T0, 50.0, 30.5, heading=0)],
                           T0)
    text = text_of(screen.draw(status, T0, 20, screen.threats(T0)))
    assert "N, passing" in text
