"""Watching: poll the sources, reconcile, store, show the nearest.

`nebo_alert watch` runs for hours, in three kinds of threads:

- one poller per source, once per 30 s: fetches and normalizes (the
  classes in app/sources/) and puts the observations on a queue. A slow or
  dead source (its retries can take minutes) never holds up another;
  a failure that outlives the retries is shown and the poller tries
  again next round instead of dying.
- one writer: takes the queue in order and hands it to the tracker,
  which checks the observations, attaches them to our threats and stores
  them. One writer, so two sources never match threats at once.
- the main thread: in a terminal, redraws the nearest threats from
  the database every few seconds (view.py), and beeps when a threat
  is about to reach home.

The threads only talk through the queue and the database (and the
Status records, each written by one thread): no locks to get wrong.
start() runs the pollers and the writer alone, which is all heatmap
needs (heat.py).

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
import queue
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

import requests
from rich import get_console
from rich.live import Live

from app import db, view
from app.sources import SOURCES
from app.tracker import Tracker

INTERVAL_S = 30  # one request per source per 30 s (SPEC.md)
REDRAW_S = 5     # how often the screen is rebuilt from the database

console = get_console()


@dataclass
class Status:
    """How a source is doing, for the screen. Each field is written by
    one thread only (poller or writer), read by the main thread."""
    host: str
    ok_at: Optional[int] = None   # when it last answered
    error: Optional[str] = None   # why the last try failed, if it did
    new: int = 0                  # observations stored this run
    rejected: Counter = field(default_factory=Counter)


def poll(source, inbox, status, stop):
    """A poller thread's life: fetch source every INTERVAL_S until stop
    and put (source name, observations, time received) on inbox for
    the writer. Its status shows on the screen: when it last answered,
    or why it failed. A failure never ends the loop: the retries in
    net.py have already waited, so it waits for the next round."""
    while not stop.is_set():
        try:
            observations = source.observations()
            now = int(time.time())
            inbox.put((source.name, observations, now))
            status.ok_at, status.error = now, None
        except requests.RequestException as exc:
            status.error = type(exc).__name__
        except (KeyError, TypeError, ValueError) as exc:
            # The source changed its format or sent garbage: show it,
            # keep watching, the next response may be fine again.
            status.error = f"unexpected response ({type(exc).__name__})"
        stop.wait(INTERVAL_S)


def write(conn, inbox, statuses, stop):
    """The writer thread's life: take what the pollers put on inbox, in
    order, and let the tracker check, match and store it, until stop.
    The only thread that writes threats, so matching across sources
    never races; it counts per source what was stored and rejected."""
    tracker = Tracker(conn, int(time.time()))
    while not stop.is_set():
        try:
            name, observations, received_at = inbox.get(timeout=1)
        except queue.Empty:
            continue
        new, rejected = tracker.add(name, observations, received_at)
        statuses[name].new += new
        statuses[name].rejected.update(rejected)


def start(db_path):
    """Start polling every source into the database at db_path, in
    background threads (daemons: they end with the program); returns
    (stop, statuses): set stop to end them early; the statuses
    {source name: Status} they keep up to date."""
    conn = db.connect(db_path)
    centres = db.area_centres(conn)
    conn.close()
    stop, inbox = threading.Event(), queue.Queue()
    sources = [cls(centres) for cls in SOURCES]
    statuses = {s.name: Status(s.host) for s in sources}
    # The writer gets its own connection: sqlite3 connections stay in
    # the thread that made them.
    threads = [threading.Thread(target=poll, daemon=True,
                                args=(s, inbox, statuses[s.name], stop))
               for s in sources]
    threads.append(threading.Thread(
        target=lambda: write(db.connect(db_path), inbox, statuses, stop),
        daemon=True))
    for t in threads:
        t.start()
    return stop, statuses


def run(db_path, home):
    """`nebo_alert watch` itself, home (a search.Match) already picked:
    start the pollers and the writer, then show the live screen until
    Ctrl+C; without a terminal only collect into the database."""
    conn = db.connect(db_path)
    stop, statuses = start(db_path)
    try:
        if console.is_terminal:
            show(conn, home, statuses)
        else:
            # No screen to redraw: just collect (see TODO.md, "Watch").
            while True:
                time.sleep(REDRAW_S)
    except KeyboardInterrupt:
        stop.set()  # threads are daemons: a pending request doesn't wait


def show(conn, home, statuses):
    """Redraw the screen every REDRAW_S, forever, beeping when the
    Bell says so. A restart forgets who has beeped: a threat already
    close beeps again, which is what someone who has just started
    watching needs to hear."""
    screen, bell = view.Screen(conn, home), view.Bell()

    def now_frame():  # the clock is read at each redraw, not once
        return frame(screen, bell, statuses, int(time.time()))
    # screen=True: the terminal's alternate screen, as htop or less use
    # it; Ctrl+C gives back the terminal as it was.
    with Live(now_frame(), console=console, auto_refresh=False,
              screen=True) as live:
        while True:
            time.sleep(REDRAW_S)
            live.update(now_frame(), refresh=True)


def frame(screen, bell, statuses, now):
    """One redraw: read the threats around home for now, beep if one
    has just come within view.BELL_S (Bell decides), and return the
    screen to show, fitted to the terminal's current size."""
    found = screen.threats(now)
    if bell.due(found, now):
        console.bell()  # the terminal's own beep: "\a"
    return screen.draw(statuses, now, console.size, found)
