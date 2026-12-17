"""Tests of watch.py: the pollers, the writer, one redraw with its beep.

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
import time
from types import SimpleNamespace

import requests

from app import db, search, view, watch
from app.sources import Neptun
from tests.common import T0, drone, make_tracker


def flaky_source(answers, stop):
    """A source whose answers are given in advance: a list of observations,
    or an exception to raise; the last answer stops the poller."""
    answers = iter(answers)

    def observations():
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        stop.set()
        return answer
    return SimpleNamespace(name="flaky", host="flaky.example",
                           observations=observations)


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


def inbox_of(items, stop):
    """A queue that hands out items, then stops the writer (as Ctrl+C
    would) the first time it runs dry."""
    items = list(items)

    def get(timeout):
        assert timeout
        if items:
            return items.pop(0)
        stop.set()
        raise watch.queue.Empty
    return SimpleNamespace(get=get)


def test_write_feeds_tracker(conn):
    """The writer stores what the pollers put in the inbox and counts
    stored and rejected observations per source."""
    stop = watch.threading.Event()
    statuses = {"s": watch.Status("s.example")}
    now = int(time.time())
    inbox = inbox_of([("s", [drone("a", now, 50.0, 30.0),
                          drone("b", now, 10.0, 30.0)], now)], stop)
    watch.write(conn, inbox, statuses, stop)
    assert statuses["s"].new == 1
    assert statuses["s"].rejected == {"outside the map": 1}


def iso(t):
    """A unix time as NEPTUN writes it."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def test_drone_comes_in(conn, monkeypatch):
    """End to end: NEPTUN reports a drone flying south at 185 km/h
    straight at home, every 30 s from 40 km away, with no heading (NEPTUN
    gives none). Each response goes through the source, the tracker and
    one redraw: no eta until the observations span motion.MIN_SPAN_S;
    then the row is bright while it comes, turns red once the drone is
    5 min out, and the terminal beeps once, at that same redraw."""
    beeps = []
    monkeypatch.setattr(watch.console, "bell", lambda: beeps.append(1))
    home = search.search(conn, "mykolaivka", ["oak"])[0][0]
    source = Neptun(db.area_centres(conn))
    tr, statuses = make_tracker(conn), {}
    screen, bell = view.Screen(conn, home), view.Bell()
    km_per_poll = 185 / 3600 * 30
    styles = []
    for k in range(12):
        t = T0 + 30 * k
        lat = home.lat + (40 - k * km_per_poll) / 111.2
        response = {"threats": [{
            "id": "trk_9", "type": "uav", "status": "active",
            "lat": lat, "lon": home.lon, "updatedAt": iso(t)}]}
        tr.add("neptun", source.parse(response), t + 5)
        watch.frame(screen, bell, statuses, t + 5)
        styles.append(view.row_style(screen.threats(t + 5)[0]))
        if k == 9:
            assert not beeps  # 26.1 km: just over 5 min to 10 km
        if k == 10:
            assert beeps == [1]  # 24.6 km: under 5 min
    assert styles == [None] * 6 + ["bold"] * 4 + ["bold red"] * 2
    assert beeps == [1]
