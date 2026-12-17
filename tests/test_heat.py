"""Tests of the heatmap (heat.py): which cities, in what order.

The small database has no cities: the tests make two of its towns
cities, Lyman (49.0, 37.0) and the Mykolaivka of Beta region (48.0,
35.0), about 180 km apart.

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

import pytest
from rich.console import Console

from app import heat, search, view, watch
from tests.common import T0, drone, make_tracker, text_of


@pytest.fixture(name="cities")
def fixture_cities(conn):
    """The small database with two cities in it."""
    conn.execute("UPDATE settlements SET type = 'city' "
                 "WHERE type = 'town'")
    conn.commit()
    return conn


def test_hottest(cities):
    """Each threat counts for the city nearest to it: two near Lyman,
    one near Mykolaivka; one far from both (over 300 km) for none;
    one seen before HIDE_S not at all."""
    make_tracker(cities).add("s", [
        drone("old", T0 - view.HIDE_S - 60, 49.1, 37.0)], T0 - 400)
    make_tracker(cities).add("s", [
        drone("a", T0, 49.2, 37.0),
        drone("b", T0, 48.7, 36.3),   # ~60 km from Lyman, ~125 from M.
        drone("c", T0, 48.2, 35.0),
        drone("far", T0, 52.0, 30.0)], T0)
    hot = heat.hottest(cities, T0 + 60)
    assert [(h.city.name, h.threats) for h in hot] == \
        [("Lyman", 2), ("Mykolaivka", 1)]
    assert len(heat.hottest(cities, T0 + 60, top=1)) == 1
    text = text_of(heat.table(hot, search.Nearest(cities)))
    assert "Lyman, South district" in text
    assert "Mykolaivka, Beta region" in text


def test_hottest_ties(cities):
    """As many threats each: the city they are nearer to first."""
    make_tracker(cities).add("s", [
        drone("a", T0, 48.1, 35.0),
        drone("b", T0, 49.4, 37.0)], T0)
    hot = heat.hottest(cities, T0)
    assert [h.city.name for h in hot] == ["Mykolaivka", "Lyman"]
    assert hot[0].km < hot[1].km


def test_hottest_quiet(cities):
    """Nothing flies: no city at all."""
    assert not heat.hottest(cities, T0)


def test_collect_shows_top_so_far(cities, monkeypatch):
    """In a terminal, collecting shows the time left, the sources and
    the top so far; without one, it only waits."""
    make_tracker(cities).add("s", [drone("a", T0, 49.5, 37.0)], T0)
    # A clock that moves 0.1 s per reading: the loop runs a few times.
    monkeypatch.setattr(heat.time, "time", (
        T0 + i / 10 for i in range(10 ** 4)).__next__)
    monkeypatch.setattr(heat.time, "sleep", lambda s: None)
    out = Console(file=io.StringIO(), force_terminal=True, width=100)
    statuses = {"s": watch.Status("example.org", ok_at=T0)}
    heat.collect(3, statuses, out, cities)
    text = out.file.getvalue()
    assert "collecting, 0:0" in text and "example.org" in text
    assert "Lyman, South district" in text
    slept = []
    monkeypatch.setattr(heat.time, "sleep", slept.append)
    heat.collect(3, statuses, Console(file=io.StringIO()), cities)
    assert slept == [3]
