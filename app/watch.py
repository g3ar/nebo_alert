"""Watching: poll the threat sources and store their points.

`nebo_alert watch` runs for hours. Each source is polled in its own
thread, once per 30 s: a source that is slow or down (its retries can
take minutes) then never holds up the other. A failure that outlives
the retries is printed and the thread tries again at the next round
instead of dying: one bad minute must not end a night of watching.

Every round asks a source object for its normalized points (the
classes in app/sources/; this module knows nothing of their formats),
stores the new ones and deletes the targets older
than a day (db.add_points, db.prune_points). Computing the threat
from these points and alerting is the next stage; for now a round
prints one line when something new arrived.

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
import threading
import time

import requests
from rich import get_console

from app import db
from app.sources import SOURCES

INTERVAL_S = 30  # one request per source per 30 s (SPEC.md)

console = get_console()


def round_once(conn, source):
    """Poll one source once and store its points.

    Returns the line to print, or None when nothing new arrived.
    """
    points = source.points()
    now = int(time.time())
    new = db.add_points(conn, source.name, points, now)
    pruned = db.prune_points(conn, now)
    if not new and not pruned:
        return None
    targets = len({p.target for p in points})
    line = f"{time.strftime('%H:%M:%S')} {source.host}: {targets} " \
           f"targets, {new} new points"
    return line + (f", {pruned} old deleted" if pruned else "")


def poll(source_class, db_path, stop):
    """Poll one source every INTERVAL_S until stop is set."""
    conn = db.connect(db_path)
    source = source_class(db.area_centres(conn))
    while not stop.is_set():
        try:
            line = round_once(conn, source)
            if line:
                console.print(line)
        except requests.RequestException as exc:
            console.print(f"[red]{source.host}: {exc}[/]; next try in "
                          f"{INTERVAL_S}s")
        except (KeyError, TypeError, ValueError) as exc:
            # The source changed its format or sent garbage: say so,
            # keep watching, the next response may be fine again.
            console.print(f"[red]{source.host}: unexpected response "
                          f"({type(exc).__name__}: {exc})[/]")
        stop.wait(INTERVAL_S)
    conn.close()


def run(db_path):
    """Poll every source until Ctrl+C."""
    stop = threading.Event()
    hosts = ", ".join(c.url.split("/")[2] for c in SOURCES)
    console.print(f"polling {hosts} every {INTERVAL_S}s; Ctrl+C to stop")
    threads = [threading.Thread(target=poll, args=(c, db_path, stop),
                                daemon=True) for c in SOURCES]
    for t in threads:
        t.start()
    try:
        while any(t.is_alive() for t in threads):
            time.sleep(1)
    except KeyboardInterrupt:
        stop.set()  # threads are daemons: a pending request doesn't wait
