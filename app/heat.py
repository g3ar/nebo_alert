"""The heatmap: which cities the threats are around right now.

`nebo_alert heatmap` polls the sources for a few minutes (the same
pollers and writer as watch, into the same database), then gives
each threat reported in the last minutes (the same ones the watch
screen shows) to the one city nearest to its
latest position: a threat circling over a city counts for that city,
not for every city within reach. The cities are ranked by how many
threats they got, and the top ones are printed as a table.

Only places tagged city are candidates: a few dozen of them, so
finding the nearest is quick, and each stands for the area around
it.

The live test picks its home the same way (tests/test_live.py).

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
from collections import Counter
from typing import NamedTuple

from rich.console import Group
from rich.live import Live
from rich.table import Table
from rich.text import Text

from app import geo, search, view

COLLECT_S = 5 * 60  # collect this long before ranking
TOP = 10            # rows in the table
REDRAW_S = 5        # the top so far is recounted this often


class Hot(NamedTuple):
    """One row of the heatmap: a city and the threats given to it."""
    city: search.Match
    threats: int    # threats nearer to it than to any other city
    km: float       # how far they are from it, on average


def cities(conn):
    """Every settlement tagged city in OSM (a few dozen: regional
    centres and the biggest cities), as search.Match: the candidates a
    threat can be given to. Towns would split one area's threats
    between a dozen places, and none would stand out."""
    return [search.Match(*row, None) for row in conn.execute(
        "SELECT id, name, type, lat, lon, area_id FROM settlements "
        "WHERE type = 'city'")]


def hottest(conn, now, top=TOP):
    """The top cities by the threats reported in the last view.HIDE_S
    (the same as the watch screen shows) that are nearer to them than
    to any other city (and within view.RADIUS_KM, so a threat far out
    at sea counts for none); ties: the threats nearer on average
    first. Cities with none are left out."""
    towns = cities(conn)
    count, km = Counter(), Counter()
    types, observations = view.recent(conn, now)
    for tid, rows in observations.items():
        if tid not in types:
            continue
        lat, lon = rows[-1][1:3]  # where it was last seen
        city, d = min(((c, geo.haversine_km(lat, lon, c.lat, c.lon))
                       for c in towns), key=lambda x: x[1],
                      default=(None, None))
        if city is not None and d <= view.RADIUS_KM:
            count[city] += 1
            km[city] += d
    hot = [Hot(c, n, km[c] / n) for c, n in count.items()]
    hot.sort(key=lambda h: (-h.threats, h.km))
    return hot[:top]


def table(hot, nearest):
    """The heatmap as a table; nearest: a search.Nearest, for the
    districts."""
    out = Table(box=None, pad_edge=False, header_style="bold")
    for name, right in (("#", True), ("city", False), ("threats", True)):
        out.add_column(name, no_wrap=True,
                       justify="right" if right else "left")
    for i, h in enumerate(hot, 1):
        out.add_row(str(i), nearest.label(h.city, region=False),
                    str(h.threats))
    return out


def collect(seconds, statuses, console, conn, top=TOP):
    """Wait seconds while the pollers collect. In a terminal, show how
    long is left and how the sources are doing, and under it the top
    so far, recounted every REDRAW_S; it disappears at the end, when
    the final table takes its place."""
    end = time.time() + seconds
    if not console.is_terminal:
        time.sleep(seconds)
        return
    nearest = search.Nearest(conn)  # loaded once: ~25 k rows
    board, counted = Text(""), 0.0

    def frame():
        left = max(int(end - time.time()), 0)
        line = Text.assemble(
            f"collecting, {left // 60}:{left % 60:02d} left \u00b7 ",
            view.footer(statuses, int(time.time())))
        return Group(line, Text(""), board)
    with Live(frame(), console=console, transient=True,
              auto_refresh=False) as live:
        while time.time() < end:
            if time.time() - counted >= REDRAW_S:
                hot = hottest(conn, int(time.time()), top)
                board = table(hot, nearest) if hot else Text(
                    "no threats around any city yet", style="dim")
                counted = time.time()
            live.update(frame(), refresh=True)
            time.sleep(min(1, max(end - time.time(), 0)))
