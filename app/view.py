"""The live screen of `watch`: the nearest threats, redrawn in place.

Every REDRAW_S (watch.py) the screen is built anew from the database:
recent() reads the last minutes, select() turns each threat within
RADIUS_KM into a Seen (its motion from motion.py, its eta), and
Screen.draw() lays them out. Nothing is kept between redraws but the
Bell's memory of who has beeped.

The whole terminal, one frame: home and the clock in the top border,
then one headline that says at a glance how things are (quiet, threats
around, threats coming, the first one close), the table of threats
within RADIUS_KM nearest first, as many as fit, and the sources in the
bottom border, a tick each while they are fine. Counters for debugging
(observations stored, rejected) stay off the screen.

Colour goes to whole rows only, by one rule (row_style): red for a
threat that reaches home within RED_S, bright for one that reaches it
later, dimmed for one unreported for STALE_S, the rest plain;
the headline takes the colour of the most urgent row. A threat no
source has reported for HIDE_S is gone. Bell decides when the
terminal beeps.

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

from rich.align import Align
from rich.cells import cell_len
from rich.console import Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from app import db, geo, motion, search

RADIUS_KM = 300
STALE_S = 3 * 60  # unreported this long: old news, a dimmed row
# A threat no source has reported for this long is off the screen (it
# stays in the database): sources drop a threat about as soon (NEPTUN
# after ~5 min without a report), and a row nobody updates only
# clutters. A source still listing it on the same spot keeps it there
# (and holding, motion.HOLD_S).
HIDE_S = 5 * 60
RED_S = 5 * 60   # reaching home sooner than this: a red row
# Reaching home sooner than this: beep, once a threat. The same as
# RED_S: the moment a row turns red is the moment to look up.
BELL_S = RED_S
QUIET_S = 5 * 60  # at most one beep per this long
NEAR_KM = 3  # closer than this to a settlement, the threat is "at" it
# Lines the screen spends besides the threat rows: the two borders, the
# headline and the blank line under it, the table's heading, the
# "... more" line.
FRAME_LINES = 6


class Seen(NamedTuple):
    """One threat as the screen sees it at one redraw: what select()
    computed from the database, everything a row and the bell need.
    Two ages, because a source may repeat an old spot: age says how
    old the position is (it drives the motion and the eta), heard how
    long the sources have been quiet about it (it dims the row)."""
    tid: int
    motion: motion.Motion
    type: str
    age: float              # s since its latest observation (its
                            # position)
    heard: float            # s since a source last reported it, its
                            # latest spot repeated included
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


def title(home, clock, width):
    """The top border's text: home on the left, the clock on the right,
    the border's line between them, for a frame width cells wide."""
    # Rich draws "╭─ " + title + " ─...─╮": six cells are its own.
    gap = max(width - 6 - cell_len(home) - cell_len(clock) - 2, 1)
    return Text.assemble((home, "bold"), " " + "\u2500" * gap + " ",
                         (clock, "bold"))


def coming(t):
    """Is a Seen threat coming this way: its course is "to you" or
    "near" (its line passes within motion.COMING_KM), or it reaches
    home?"""
    return (t.eta is not None
            or motion.course_now(t.motion, t.age) in motion.COMING)


def headline(found):
    """How things are, in one line: quiet, threats around but none
    coming, or how many are coming and how soon the first reaches
    home, if any will."""
    n = sum(1 for t in found if coming(t))
    etas = [t.eta for t in found if t.eta is not None]
    if etas:
        first = min(etas)
        when = "is here" if first == 0 else f"in {ago(first)}"
        return Text(f" \u25b2 {n} coming \u2014 first {when} ",
                    style="bold white on red" if first <= RED_S
                    else "bold yellow")
    if n:
        return Text(f" \u25b2 {n} coming ", style="bold yellow")
    if found:
        return Text(f"{len(found)} threats within {RADIUS_KM} km, "
                    "none coming")
    return Text(f"\u2713 quiet \u2014 no threats within {RADIUS_KM} km",
                style="green")


def footer(status, now):
    """The sources, for the bottom border: a tick and how long ago each
    answered, its error if the last try failed, or "waiting"."""
    text = Text()
    for s in status.values():
        if text:
            text.append(" \u00b7 ")
        text.append(f"{s.host} ")
        if s.error:
            text.append(f"\u2717 {s.error}", style="red")
        elif s.ok_at:
            text.append(f"\u2713 {ago(now - s.ok_at)}", style="green")
        else:
            text.append("waiting", style="yellow")
    return text


def location(nearest, lat, lon):
    """Where a threat is, by the nearest settlement: "Широке" when it
    is right there, "12 km NE of Широке" otherwise, with its district
    and region after it, so a little-known town still says where."""
    found = nearest.find(lat, lon)
    if found is None:
        return "-"
    m, km = found
    where = nearest.label(m)
    if km <= NEAR_KM:
        return where
    east, north = geo.to_km(m.lat, m.lon, lat, lon)
    return f"{km:.0f} km {geo.compass(geo.bearing(east, north))} of {where}"


def course(t):
    """Where a Seen threat flies and what that means for home, the
    arrow pointing the way it flies: "\u2199 to you" (it will be
    overhead), "\u2190 70 km off" (it will pass that close),
    "\u2192 passing", "\u2191 away", "\u2193 passed"; "holding" when it
    has stood near one place for minutes; "?" while the heading is
    unknown. Where the threat is now, the location column says."""
    m = t.motion
    if m.course == "holding":
        return "holding"  # circling near one place: no heading to give
    if m.heading is None:
        return "?"
    way = motion.course_now(m, t.age)
    if way == "near":
        way = f"{m.miss:.0f} km off"
    return f"{geo.arrow(m.heading)} {way}"


def row_style(t):
    """The one style of a Seen threat's row, the first that fits: red
    when it reaches home within RED_S, bright when it is coming (old
    news or not: either it is still coming), dimmed when no source has
    reported it for STALE_S, plain otherwise."""
    if t.eta is not None and t.eta <= RED_S:
        return "bold red"
    if coming(t):
        return "bold"
    if t.heard > STALE_S:
        return "dim"
    return None


def eta(t):
    """The eta cell of a Seen threat: time left until it reaches home,
    "4m" or "now"; "~15m" until it passes closest when it only passes
    near (its course says how near), for the picture only: no red, no
    beep; "-" when neither."""
    if t.eta is not None:
        return "now" if t.eta == 0 else ago(t.eta)
    m = t.motion
    if motion.course_now(m, t.age) == "near" and m.closest is not None:
        return f"~{ago(m.closest - t.age)}"
    return "-"


def speed(t):
    """A Seen threat's speed: "~430 km/h" measured; "\u2248500 km/h"
    the typical one of its type, which its eta counts with when it
    has a heading but no measured speed; "-" when neither."""
    m = t.motion
    if m.speed is not None:
        return f"~{m.speed:.0f} km/h"
    typical = motion.TYPICAL_KMH.get(t.type)
    if m.heading is not None and typical:
        return f"\u2248{typical} km/h"
    return "-"


def row(t):
    """The table cells of a Seen threat, in COLUMNS order, but its
    location: that one needs the Screen's Nearest to look up."""
    return (f"{t.motion.distance:.0f} km", t.type, course(t), eta(t),
            speed(t))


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
        """Should it beep now? Yes when one of the Seen threats has just
    come within BELL_S of home for the first time, and the last beep
    is QUIET_S ago or more. Each threat is remembered after that, so
    it never beeps twice, nor late."""
        new = {t.tid for t in seen
               if t.eta is not None and t.eta <= BELL_S} - self.done
        if not new:
            return False
        self.done |= new
        if self.last is not None and now - self.last < QUIET_S:
            return False
        self.last = now
        return True


def recent(conn, now):
    """What select() reads from the database for now: (types {id:
    (type, last_seen)}, observations {id: rows})."""
    # The motion needs the observations of its whole window, which
    # reaches further back. A threat whose position is older than that
    # is off the screen even if a source still repeats it: a spot that
    # old says nothing of where it is now.
    return (db.recent_threats(conn, now - HIDE_S),
            db.threat_observations(conn, now - HIDE_S - motion.WINDOW_S))


def select(home, types, observations, now):
    """The Seen threats within RADIUS_KM of home (a search.Match),
    nearest first: those reported in the last HIDE_S; types and
    observations as recent() gives them."""
    out = []
    for tid, rows in observations.items():
        if tid not in types:
            continue
        type_, last_seen = types[tid]
        m = motion.motion(home.lat, home.lon, rows, type_,
                          last_seen - rows[-1][0])
        age, heard = now - rows[-1][0], now - last_seen
        if m.distance <= RADIUS_KM:
            out.append(Seen(tid, m, type_, age, heard, rows[-1][1],
                            rows[-1][2], motion.arrival(m, age)))
    return sorted(out, key=lambda t: t.motion.distance)


class Screen:
    """The screen of one watch run, bound to home: reads the threats
    around it from the database (threats) and lays them out in one
    frame (draw). It loads the settlements for the location column
    once, at the start; everything else is read anew each redraw."""

    # No age column: staring at the screen, nobody reads it; old news
    # is dimmed (row_style), and the eta already counts the age in.
    COLUMNS = ("dist", "type", "course", "eta", "speed", "location")
    RIGHT = ("dist", "eta", "speed")  # numbers align right

    def __init__(self, conn, home):
        """conn: the database; home: the search.Match watched for."""
        self.conn, self.home = conn, home
        self.nearest = search.Nearest(conn)  # loaded once: ~25 k rows
        self.label = self.nearest.label(home, region=False)

    def threats(self, now):
        """The Seen threats within RADIUS_KM of home at now, nearest first:
    read from the database and computed afresh at every redraw."""
        return select(self.home, *recent(self.conn, now), now)

    def draw(self, status, now, size, found):
        """The whole screen for this moment, size (width, height) of
        the terminal; found: the Seen threats, as threats() gave them."""
        width, height = size
        if found:
            body = Group(headline(found), Text(""), self.table(
                found, max(height - FRAME_LINES, 1)))
        else:  # nothing to tabulate: the headline alone, in the middle
            body = Align.center(headline(found), vertical="middle",
                                height=max(height - 2, 1))
        clock = time.strftime("%H:%M:%S", time.localtime(now))
        return Panel(body, title=title(self.label, clock, width),
                     title_align="left", subtitle=footer(status, now),
                     subtitle_align="left", height=height, width=width)

    def table(self, found, room):
        """The threats table: as many rows as room lines allow, nearest
    first, so the closest threats are never cut; the rest are counted
    in one dim line under it. Location takes the width left over and
    is cut with an ellipsis, the other columns never wrap."""
        table = Table(box=None, pad_edge=False, header_style="bold",
                      expand=True)
        for name in self.COLUMNS:
            table.add_column(name, no_wrap=True, justify="right"
                             if name in self.RIGHT else "left",
                             ratio=1 if name == "location" else None,
                             overflow="ellipsis")
        for t in found[:room]:
            table.add_row(*row(t), location(self.nearest, t.lat, t.lon),
                          style=row_style(t))
        if len(found) <= room:
            return table
        return Group(table, Text(f"... {len(found) - room} more within "
                                 f"{RADIUS_KM} km", style="dim"))
