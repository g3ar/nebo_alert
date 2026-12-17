"""The heatmap: which cities the threats are around right now.

`nebo_alert heatmap` polls the sources for a few minutes (the same
pollers and writer as watch, into the same database), then looks at
the country from every city at once: each city is taken as home and
gets the threats watch would show for it (view.select). The cities
are ranked by how many threats are coming their way, then by how
many are around at all, and the top ones are printed as a table.

Only places tagged city are candidates: a few dozen of them, so
asking for each is quick, and they are far enough apart that the top
is not one cluster of neighbours with the same numbers.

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
from typing import NamedTuple, Optional

from rich.console import Group
from rich.live import Live
from rich.table import Table
from rich.text import Text

from app import search, view

COLLECT_S = 5 * 60  # collect this long before ranking
TOP = 10            # rows in the table
REDRAW_S = 5        # the top so far is recounted this often


class Hot(NamedTuple):
    """A city as the heatmap sees it."""
    city: search.Match
    coming: int             # threats coming its way (view.coming)
    around: int             # threats watch would show for it
    first: Optional[float]  # s until the first reaches it; None: none


def cities(conn):
    """Every settlement tagged city, as search.Match."""
    return [search.Match(*row, None) for row in conn.execute(
        "SELECT id, name, type, lat, lon, area_id FROM settlements "
        "WHERE type = 'city'")]


def hottest(conn, now, top=TOP):
    """The top cities by threats coming, then around, then the
    soonest arrival; cities with no threats around are left out."""
    types, observations = view.recent(conn, now)
    out = []
    for city in cities(conn):
        found = view.select(city, types, observations, now)
        if not found:
            continue
        etas = [t.eta for t in found if t.eta is not None]
        out.append(Hot(city, sum(1 for t in found if view.coming(t)),
                       len(found), min(etas) if etas else None))
    out.sort(key=lambda h: (-h.coming, -h.around,
                            float("inf") if h.first is None else h.first))
    return out[:top]


def table(hot, nearest):
    """The heatmap as a table; nearest: a search.Nearest, for the
    districts."""
    out = Table(box=None, pad_edge=False, header_style="bold")
    for name, right in (("#", True), ("city", False), ("coming", True),
                        ("around", True), ("first in", True)):
        out.add_column(name, no_wrap=True,
                       justify="right" if right else "left")
    for i, h in enumerate(hot, 1):
        out.add_row(str(i), f"{h.city.name}, {nearest.district(h.city)}",
                    str(h.coming), str(h.around), view.eta(h.first),
                    style="bold" if h.coming else None)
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
