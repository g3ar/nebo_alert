"""The live test of watch: real sources, real threats, ~6 minutes.

Run on demand with `pipenv run live`; `pipenv run test` skips it (it
needs the network and the built database, and takes minutes). Waiting
for a drone over one's own head to see whether the script works is no
plan; this test goes where the threats are:

1. it polls every source for COLLECT_S with the real pollers and
   writer, into a copy of the database (the real one is not touched);
2. it picks home: the settlement with the most active threats
   within AROUND_KM;
3. it watches home for COLLECT_S more, redrawing as watch does
   and recording every frame and every beep;
4. it checks what must hold on any data: the sources answer in the
   format we read, the stored data is consistent, speeds are
   plausible, the eta runs down with the clock, the bell keeps its
   rules, every threat on the screen has a position.

If nothing flies anywhere, it is skipped: there is nothing to check.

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
import os
import queue
import shutil
import threading
import time
from collections import Counter

import pytest

from app import db, geo, search, tracker, view, watch
from app.sources import SOURCES
from tests.common import text_of

pytestmark = pytest.mark.live

COLLECT_S = 3 * 60   # each phase: picking home, watching it
AROUND_KM = 30       # "around" a settlement
ACTIVE_S = view.STALE_S  # active: an observation in the last 3 min
TYPE_RANK = {"city": 3, "town": 2, "village": 1}  # ties: the bigger


def say(text):
    """Progress, shown with pytest -s (pipenv run live does that)."""
    print(f"{time.strftime('%H:%M:%S')} {text}", flush=True)


@pytest.fixture(name="live_db")
def fixture_live_db(tmp_path):
    """A copy of the real database without its threats: the gazetteer
    is needed, the threats the real watch collected are not."""
    if not os.path.exists(db.DB_PATH):
        pytest.skip("no database: run nebo_alert init first")
    path = str(tmp_path / "nebo_alert.db")
    shutil.copy(db.DB_PATH, path)
    conn = db.connect(path)
    conn.execute("DELETE FROM observations")
    conn.execute("DELETE FROM threats")
    conn.commit()
    yield path, conn
    conn.close()


def start(db_path, stop):
    """The pollers and the writer of watch.run, without the screen;
    returns the statuses they keep up to date."""
    conn = db.connect(db_path)
    sources = [cls(db.area_centres(conn)) for cls in SOURCES]
    conn.close()
    statuses = {s.name: watch.Status(s.host) for s in sources}
    inbox = queue.Queue()
    for s in sources:
        threading.Thread(target=watch.poll, daemon=True,
                         args=(s, inbox, statuses[s.name], stop)).start()
    threading.Thread(
        target=lambda: watch.write(db.connect(db_path), inbox, statuses,
                                   stop), daemon=True).start()
    return statuses


def active(conn, now):
    """The latest (lat, lon) of each threat active at now."""
    rows = db.threat_observations(conn, now - ACTIVE_S)
    return [r[-1][1:3] for r in rows.values()]


def pick_home(conn, now):
    """The settlement (search.Match) with the most active threats
    within AROUND_KM, and how many; (None, 0) if nothing is active."""
    nearest = search.Nearest(conn)
    count, km = Counter(), Counter()
    rings = int(AROUND_KM / 111 / nearest.CELL_DEG) + 2
    for lat, lon in active(conn, now):
        centre = nearest.cell(lat, lon)
        for r in range(rings + 1):
            for m in nearest.ring(centre, r):
                d = geo.haversine_km(lat, lon, m.lat, m.lon)
                if d <= AROUND_KM:
                    count[m] += 1
                    km[m] += d
    if not count:
        return None, 0
    best = max(count, key=lambda m: (count[m], TYPE_RANK.get(m.type, 0),
                                     -km[m]))
    return best, count[best]


def wait(seconds, conn, what):
    """Sleep in steps of 30 s, telling how many threats are active."""
    end = time.time() + seconds
    while time.time() < end:
        time.sleep(min(30, end - time.time()))
        say(f"{what}: {len(active(conn, int(time.time())))} active "
            "threats in the country")


def watch_home(conn, home, statuses, monkeypatch):
    """Redraw for home every REDRAW_S for COLLECT_S, through
    watch.frame; returns (frames: [(now, [Seen])], beep times, the
    last screen as text)."""
    frames, beeps = [], []
    screen, bell = view.Screen(conn, home), view.Bell()
    threats = screen.threats

    def recorded(now):
        found = threats(now)
        frames.append((now, found))
        return found
    monkeypatch.setattr(screen, "threats", recorded)
    monkeypatch.setattr(watch.console, "bell",
                        lambda: beeps.append(frames[-1][0]))
    end, text = time.time() + COLLECT_S, ""
    while time.time() < end:
        text = text_of(watch.frame(screen, bell, statuses,
                                   int(time.time())))
        if len(frames) % 6 == 0:  # every 30 s
            found = frames[-1][1]
            say(f"watching: {len(found)} threats within "
                f"{view.RADIUS_KM} km, "
                f"{sum(1 for t in found if t.eta is not None)} coming, "
                f"{len(beeps)} beeps")
        time.sleep(watch.REDRAW_S)
    return frames, beeps, text


def test_live(live_db, monkeypatch):
    """Collect, pick home, watch it, check."""
    path, conn = live_db
    stop = threading.Event()
    statuses = start(path, stop)
    try:
        say(f"collecting for {COLLECT_S} s to find home")
        wait(COLLECT_S, conn, "collecting")
        home, n = pick_home(conn, int(time.time()))
        if home is None:
            pytest.skip("quiet: no active threats anywhere")
        nearest = search.Nearest(conn)
        say(f"home: {home.name}, {nearest.district(home)}: "
            f"{n} active threats within {AROUND_KM} km")
        frames, beeps, text = watch_home(conn, home, statuses,
                                           monkeypatch)
    finally:
        stop.set()
    print(text)
    say(f"beeps: {len(beeps)}")
    check_sources(statuses)
    check_database(conn)
    check_frames(frames, nearest)
    check_bell(frames, beeps)


def check_sources(statuses):
    """Every source answered, in a format we can read, and the tracker
    found few of its observations impossible."""
    for s in statuses.values():
        say(f"{s.host}: {s.new} observations stored, rejected "
            f"{dict(s.rejected) or 'none'}, last error {s.error}")
        assert s.ok_at, f"{s.host} never answered"
        assert not (s.error or "").startswith("unexpected"), \
            f"{s.host} changed its format: {s.error}"
        jumps = s.rejected.get("impossible jump", 0)
        assert jumps <= max(3, s.new // 10), \
            f"{s.host}: {jumps} impossible jumps of {s.new} observations"


def check_database(conn):
    """Threats and observations agree: each threat has observations,
    its last_seen is its latest observation, and none is stored twice."""
    assert not conn.execute(
        "SELECT COUNT(*) FROM threats WHERE id NOT IN "
        "(SELECT threat_id FROM observations)").fetchone()[0]
    assert not conn.execute(
        "SELECT COUNT(*) FROM threats t WHERE last_seen != "
        "(SELECT MAX(observed_at) FROM observations WHERE threat_id = t.id)"
        ).fetchone()[0]
    assert not conn.execute(
        "SELECT COUNT(*) FROM (SELECT 1 FROM observations GROUP BY source, "
        "source_id, observed_at HAVING COUNT(*) > 1)").fetchone()[0]


def check_frames(frames, nearest):
    """Speeds a threat of its type can fly; positions for every threat;
    the eta runs down with the clock while no new observation comes."""
    last = {}  # threat id -> (now, Seen) of the frame before
    for now, found in frames:
        for t in found:
            if t.motion.speed is not None and t.type in tracker.MAX_KMH:
                assert t.motion.speed <= tracker.MAX_KMH[t.type], \
                    f"{t.type} at {t.motion.speed:.0f} km/h"
            if t.tid in last:
                check_eta(*last[t.tid], now, t)
            last[t.tid] = (now, t)
    for t in frames[-1][1]:
        assert view.position(nearest, t.lat, t.lon) != "-"


def check_eta(then, before, now, t):
    """Between two frames without a new observation of threat t, its eta
    drops by the time between them (or ends: gone past, too old)."""
    passed = now - then
    if abs((t.age - before.age) - passed) > 1:
        return  # a new observation came: the line itself has moved
    if before.eta is None:
        assert t.eta is None, f"threat {t.tid}: eta out of nowhere"
    elif t.eta is not None:
        assert t.eta == pytest.approx(max(before.eta - passed, 0),
                                      abs=1), f"threat {t.tid}: eta jumps"


def check_bell(frames, beeps):
    """Beeps keep QUIET_S apart, each one has a threat within BELL_S,
    and the first threat to come within BELL_S did beep."""
    for a, b in zip(beeps, beeps[1:]):
        assert b - a >= view.QUIET_S
    close = {now for now, found in frames
             if any(t.eta is not None and t.eta <= view.BELL_S
                    for t in found)}
    assert set(beeps) <= close
    if close:
        assert beeps and beeps[0] == min(close)
