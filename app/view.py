"""The live screen of `watch`: the nearest threats, redrawn in place.

A header with the clock and how each source is doing, then a table of
the threats within RADIUS_KM, nearest first, as many as fit the
window. Colour goes to whole rows only, by one rule (row_style): red
for a threat that reaches home within RED_S, bright for one that
reaches it later, dimmed for one unseen for STALE_S, the rest plain; a
threat is gone after HIDE_S. Bell decides when the terminal beeps.
This module only draws: the numbers come from the database (the
tracker's reconciled threats) through motion.motion.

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
from rich.table import Table
from rich.text import Text

from app import db, geo, motion, search

RADIUS_KM = 300
STALE_S = 3 * 60
HIDE_S = 30 * 60
RED_S = 5 * 60   # reaching home sooner than this: a red row
BELL_S = 3 * 60  # reaching home sooner than this: beep, once a threat
QUIET_S = 5 * 60  # at most one beep per this long
NEAR_KM = 3  # closer than this to a settlement, the threat is "at" it
# Lines the screen spends besides the threat rows: the header (clock,
# one per source), the table's heading and rule, the "... more" line.
FRAME_LINES = 5


class Seen(NamedTuple):
    """A threat as the screen sees it now."""
    tid: int
    motion: motion.Motion
    type: str
    age: float              # s since its latest observation
    lat: float              # its latest position
    lon: float
    eta: Optional[float]    # s until it reaches home; None if it won't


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
        line.append(f"  {s.new} observations")
        if s.rejected:
            why = ", ".join(f"{n} {r}" for r, n in s.rejected.items())
            line.append(f", rejected: {why}", style="yellow")
        lines.append(line)
    return lines


def position(nearest, lat, lon):
    """Where a threat is, by the nearest settlement: "Широке" when it
    is right there, "12 km NE of Широке" otherwise, with the district
    after it, so an unknown village still says where."""
    found = nearest.find(lat, lon)
    if found is None:
        return "-"
    m, km = found
    where = f"{m.name}, {nearest.district(m)}"
    if km <= NEAR_KM:
        return where
    east, north = geo.to_km(m.lat, m.lon, lat, lon)
    return f"{km:.0f} km {geo.compass(geo.bearing(east, north))} of {where}"


def course(t):
    """Where a Seen threat flies and what that means for home: "SW, to
    you", "E, passing", "N, away", "S, passed"; "?" while the heading
    is unknown. Where the threat is now, the position column says."""
    m = t.motion
    if m.heading is None:
        return "?"
    return f"{geo.compass(m.heading)}, {motion.course_now(m, t.age)}"


def row_style(t):
    """The one style of a Seen threat's row, the first that fits: red
    when it reaches home within RED_S, bright when it reaches it later
    (old news or not: either it is still coming), dimmed when its news
    is old, plain otherwise."""
    if t.eta is not None:
        return "bold red" if t.eta <= RED_S else "bold"
    if t.age > STALE_S:
        return "dim"
    return None


def eta(seconds):
    """Time left until a threat reaches home: "4m", "now", "-"."""
    if seconds is None:
        return "-"
    return "now" if seconds == 0 else ago(seconds)


def row(t):
    """The table cells of a Seen threat, but its position."""
    m = t.motion
    speed = f"~{m.speed:.0f} km/h" if m.speed is not None else "-"
    return (f"{m.distance:.0f} km", t.type, course(t), eta(t.eta), speed,
            ago(t.age))


class Bell:  # pylint: disable=too-few-public-methods
    # One question with memory behind it; a closure would hide the
    # state that tests and readers want to see.
    """When to beep: as a threat first comes within BELL_S of home, but
    never sooner than QUIET_S after the last beep. A threat that comes
    within BELL_S during that pause doesn't beep later either: its row
    is red anyway, and a late beep would only blur what it means."""

    def __init__(self):
        self.done = set()   # threats that had their beep (or pause)
        self.last = None    # when it last beeped

    def due(self, seen, now):
        """Should it beep now, for the Seen threats?"""
        new = {t.tid for t in seen
               if t.eta is not None and t.eta <= BELL_S} - self.done
        if not new:
            return False
        self.done |= new
        if self.last is not None and now - self.last < QUIET_S:
            return False
        self.last = now
        return True


class Screen:
    """The screen of one watch run: what to read and around where."""

    COLUMNS = ("dist", "type", "course", "eta", "speed", "age",
               "position")
    RIGHT = ("dist", "eta", "speed", "age")  # numbers align right

    def __init__(self, conn, home):
        """conn: the database; home: the search.Match watched for."""
        self.conn, self.home = conn, home
        self.nearest = search.Nearest(conn)  # loaded once: ~25 k rows

    def threats(self, now):
        """The Seen threats within RADIUS_KM seen in the last HIDE_S,
        nearest first."""
        since = now - HIDE_S
        types = db.recent_targets(self.conn, since)
        out = []
        for tid, rows in db.target_points(self.conn, since).items():
            if tid not in types:
                continue
            type_ = types[tid][0]
            m = motion.motion(self.home.lat, self.home.lon, rows, type_)
            if m.distance <= RADIUS_KM:
                age = now - rows[-1][0]
                out.append(Seen(tid, m, type_, age, rows[-1][1],
                                rows[-1][2], motion.arrival(m, age)))
        return sorted(out, key=lambda t: t.motion.distance)

    def draw(self, status, now, height, found):
        """The whole screen for this moment, fitted to height lines;
        found: the Seen threats, as threats() gave them."""
        table = Table(box=None, pad_edge=False, header_style="bold")
        for name in self.COLUMNS:
            table.add_column(name, justify="right" if name in self.RIGHT
                             else "left")
        room = max(height - FRAME_LINES - len(status), 1)
        for t in found[:room]:
            table.add_row(*row(t), position(self.nearest, t.lat, t.lon),
                          style=row_style(t))
        parts = header(status, now) + [table]
        if not found:
            parts.append(Text(f"no threats within {RADIUS_KM} km"))
        elif len(found) > room:
            parts.append(Text(f"... {len(found) - room} more within "
                              f"{RADIUS_KM} km"))
        return Group(*parts)
