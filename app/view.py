"""The live screen of `watch`: the nearest targets, redrawn in place.

A header with the clock and how each source is doing, then a table of
the targets within RADIUS_KM, nearest first, as many as fit the
window. A target unseen for STALE_S is dimmed, and gone after HIDE_S.
This module only draws: the numbers come from the database (the
tracker's reconciled targets) through motion.motion.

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

from rich.console import Group
from rich.table import Table
from rich.text import Text

from app import db, geo, motion, search

RADIUS_KM = 300
STALE_S = 3 * 60
HIDE_S = 30 * 60
NEAR_KM = 3  # closer than this to a settlement, the target is "at" it
# Lines the screen spends besides the target rows: the header (clock,
# one per source), the table's heading and rule, the "... more" line.
FRAME_LINES = 5


def ago(seconds):
    """A short age: 40s, 6m, 2h."""
    if seconds < 60:
        return f"{max(seconds, 0):.0f}s"
    if seconds < 3600:
        return f"{seconds // 60:.0f}m"
    return f"{seconds // 3600:.0f}h"


def header(status, now):
    """The clock and one line per source: when it last answered, its
    error if the last try failed, what the tracker rejected."""
    lines = [Text(time.strftime("%H:%M:%S", time.localtime(now)),
                  style="bold")]
    for s in status.values():
        line = Text(f"{s.host} ")
        if s.error:
            line.append(f"x {s.error}", style="red")
        elif s.ok_at:
            line.append(f"ok {ago(now - s.ok_at)} ago", style="green")
        else:
            line.append("waiting", style="yellow")
        line.append(f"  {s.new} points")
        if s.rejected:
            why = ", ".join(f"{n} {r}" for r, n in s.rejected.items())
            line.append(f", rejected: {why}", style="yellow")
        lines.append(line)
    return lines


def position(nearest, lat, lon):
    """Where a target is, by the nearest settlement: "Широке" when it
    is right there, "12 km NE of Широке" otherwise, with the district
    after it (dimmed), so an unknown village still says where."""
    found = nearest.find(lat, lon)
    if found is None:
        return Text("-")
    m, km = found
    text = Text()
    if km > NEAR_KM:
        east, north = geo.to_km(m.lat, m.lon, lat, lon)
        text.append(f"{km:.0f} km {geo.compass(geo.bearing(east, north))}"
                    " of ")
    text.append(m.name)
    text.append(f", {nearest.district(m)}", style="dim")
    return text


def row(m, type_, age):
    """The table cells of one target, but its position."""
    speed = f"~{m.speed:.0f} km/h" if m.speed is not None else "-"
    heading = f"-> {geo.compass(m.heading)}" \
        if m.heading is not None else "?"
    trend = {True: "closing", False: "receding", None: "-"}[m.closing]
    return (f"{m.distance:.0f} km",
            geo.compass(geo.bearing(m.east, m.north)), type_, heading,
            speed, trend, ago(age))


class Screen:
    """The screen of one watch run: what to read and around where."""

    COLUMNS = ("dist", "dir", "type", "heading", "speed", "trend", "age",
               "position")
    RIGHT = ("dist", "speed", "age")  # numbers align right

    def __init__(self, conn, home):
        """conn: the database; home: the search.Match watched for."""
        self.conn, self.home = conn, home
        self.nearest = search.Nearest(conn)  # loaded once: ~25 k rows

    def targets(self, now):
        """[(Motion, type, age in s, (lat, lon))] of the targets within
        RADIUS_KM seen in the last HIDE_S, nearest first."""
        since = now - HIDE_S
        types = db.recent_targets(self.conn, since)
        out = []
        for tid, rows in db.target_points(self.conn, since).items():
            if tid not in types:
                continue
            m = motion.motion(self.home.lat, self.home.lon, rows)
            if m.distance <= RADIUS_KM:
                out.append((m, types[tid][0], now - rows[-1][0],
                            rows[-1][1:3]))
        return sorted(out, key=lambda x: x[0].distance)

    def draw(self, status, now, height):
        """The whole screen for this moment, fitted to height lines."""
        found = self.targets(now)
        table = Table(box=None, pad_edge=False, header_style="bold")
        for name in self.COLUMNS:
            table.add_column(name, justify="right" if name in self.RIGHT
                             else "left")
        room = max(height - FRAME_LINES - len(status), 1)
        for m, type_, age, (lat, lon) in found[:room]:
            table.add_row(*row(m, type_, age),
                          position(self.nearest, lat, lon),
                          style="dim" if age > STALE_S else None)
        parts = header(status, now) + [table]
        if not found:
            parts.append(Text(f"no targets within {RADIUS_KM} km"))
        elif len(found) > room:
            parts.append(Text(f"... {len(found) - room} more within "
                              f"{RADIUS_KM} km"))
        return Group(*parts)
