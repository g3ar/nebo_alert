"""How a threat moves: speed, heading, and where that takes it.

The motion vector is a least-squares line through the threat's
observations of the last minutes (SPEC.md, "Processing"), not the step
between its last two: positions are rough, and one bad observation
would swing a two-point vector anywhere. With a single observation
there is nothing to measure; then the heading a source gave, if any,
still says where the threat is going, at the typical speed of its
type.

Where that takes it: the line is extended straight ahead. Two circles
around home ask two questions. Is it coming this way? The course is
"to you" while the line is still closing in on home and will pass
within COMING_KM of it ("passed" once the line has taken it by the
closest point), "away" when it flies off, "passing" otherwise. Will
it be overhead? It "reaches" home when the line enters the circle of
REACH_KM (positions are rough to about that much); the times it
enters and leaves that circle count from its latest observation, so
whatever the sources lag behind is already spent from them; arrival()
turns them into the time left now.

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
import math
from dataclasses import dataclass
from typing import Optional

from app import geo

WINDOW_S = 10 * 60  # the regression uses the observations of the last 10 min
MIN_SPAN_S = 30     # observations closer in time than this measure nothing
# Below this speed the "motion" is the scatter of rough positions of a
# threat that the sources keep placing at one settlement: neither speed
# nor heading.
STILL_KMH = 20
# Standing like that for this long is "holding": Shaheds circle near a
# town before they strike, and channels keep posting "over X", which the
# sources put at X's centre each time. Shorter, it is just unknown.
HOLD_S = 3 * 60
REACH_KM = 10  # the line passing this close to home reaches it
# The line passing this close to home: the threat is coming this way.
# Far wider than REACH_KM: a Shahed passing 50 km off may turn, and
# whoever watches wants to see it before it is overhead.
COMING_KM = 100
# The speed assumed when only a source's heading is known, km/h, by
# type. Types not listed (ballistic, unknown) get no arrival time.
TYPICAL_KMH = {"drone": 185, "piston_drone": 185, "jet_drone": 500,
               "cruise": 800, "bomb": 400}
# A straight line says little after this long without news: no arrival
# time from a latest observation older than this.
GUESS_S = 10 * 60


@dataclass
class Motion:  # pylint: disable=too-many-instance-attributes
    # One plain record of what the observations tell; splitting it would only
    # scatter fields that are always read together.
    """A threat's motion as far as its observations tell."""
    east: float                 # its latest position, km from home
    north: float
    speed: Optional[float]      # km/h, measured; None if unknown
    heading: Optional[float]    # degrees from north; None if unknown
    course: Optional[str]       # "to you" (within COMING_KM),
                                # "passing", "away", "holding"
                                # (standing for HOLD_S); None if the
                                # heading is unknown
    enter: Optional[float]      # s after its latest observation when it comes
    leave: Optional[float]      # within REACH_KM of home and leaves
                                # again; None if it doesn't or the
                                # speed is unknown
    closest: Optional[float] = None  # s after its latest observation
                                # when a threat "to you" passes
                                # closest; None otherwise or if the
                                # speed is unknown

    @property
    def distance(self):
        """Distance from home, km."""
        return math.hypot(self.east, self.north)


def slope(ts, vs):
    """Least-squares slope of values vs against times ts."""
    mt, mv = sum(ts) / len(ts), sum(vs) / len(vs)
    var = sum((t - mt) ** 2 for t in ts)
    return sum((t - mt) * (v - mv) for t, v in zip(ts, vs)) / var


def along(east, north, heading):
    """How far, km along the heading, a threat east, north km from home
    is past its closest point to home: < 0 while flying closer."""
    return east * math.sin(math.radians(heading)) + \
        north * math.cos(math.radians(heading))


def reach(east, north, heading, radius=REACH_KM):
    """Where, km along the heading, a threat east, north km from home
    enters the circle of radius km around home and leaves it: (enter,
    leave), enter 0 if it is inside already; None if the line misses
    the circle or the circle is behind."""
    past = along(east, north, heading)
    miss2 = east ** 2 + north ** 2 - past ** 2  # closest pass, squared
    if miss2 > radius ** 2:
        return None
    half = math.sqrt(radius ** 2 - miss2)
    if -past + half <= 0:
        return None
    return max(-past - half, 0), -past + half


def course(east, north, heading):
    """What a heading means for home: "to you" while the threat closes
    in and its line passes within COMING_KM, "away" once it is past
    its closest point, "passing" otherwise; None when the heading is
    unknown."""
    if heading is None:
        return None
    past = along(east, north, heading)
    if past >= 0:
        return "away"
    if reach(east, north, heading, COMING_KM):
        return "to you"
    return "passing"


def measure(home_lat, home_lon, recent):
    """(speed km/h, heading, holding) from the recent rows; speed and
    heading may be None; holding is True for a threat that has stood
    on one spot for HOLD_S."""
    ts = [r[0] for r in recent]
    if ts[-1] - ts[0] < MIN_SPAN_S:
        # Nothing to measure: the latest heading a source gave.
        return None, next((r[3] for r in reversed(recent)
                           if r[3] is not None), None), False
    xy = [geo.to_km(home_lat, home_lon, r[1], r[2]) for r in recent]
    ve = slope(ts, [p[0] for p in xy])  # km/s
    vn = slope(ts, [p[1] for p in xy])
    speed = math.hypot(ve, vn) * 3600
    if speed < STILL_KMH:
        # "~0 km/h" would claim a measurement; standing is the news.
        return None, None, ts[-1] - ts[0] >= HOLD_S
    return speed, geo.bearing(ve, vn), False


def motion(home_lat, home_lon, rows, type_=None):
    """The Motion of a threat from its observations.

    rows: [(observed_at, lat, lon, heading, ...)] in time order, as
    db.threat_observations gives them; type_ picks the typical speed when
    there is a heading but nothing to measure the speed from.
    """
    last = rows[-1]
    east, north = geo.to_km(home_lat, home_lon, last[1], last[2])
    speed, heading, holding = measure(
        home_lat, home_lon, [r for r in rows if r[0] >= last[0] - WINDOW_S])
    way = "holding" if holding else course(east, north, heading)
    return Motion(east, north, speed, heading, way,
                  *times(east, north, heading, way,
                         speed or TYPICAL_KMH.get(type_)))


def times(east, north, heading, way, kmh):
    """(enter, leave, closest) of a Motion: s after the observation
    east, north km from home until the threat enters the circle of
    REACH_KM and leaves it, and until a threat on course way passes
    closest if way is "to you"; None for what the line or the speed
    kmh (None: unknown) doesn't tell."""
    if heading is None or not kmh:
        return None, None, None
    span = reach(east, north, heading)
    enter, leave = ((km / kmh * 3600 for km in span) if span
                    else (None, None))
    closest = (-along(east, north, heading) / kmh * 3600
               if way == "to you" else None)
    return enter, leave, closest


def course_now(m, age):
    """The course of Motion m now, its latest observation age s old: as at
    that observation, but "passed" once the line has taken it by its
    closest point to home (when the speed says when)."""
    if m.course == "to you" and m.closest is not None and age >= m.closest:
        return "passed"
    return m.course


def arrival(m, age):
    """Seconds left now until Motion m, whose latest observation is age s
    old, comes within REACH_KM of home: 0 if it is there already; None
    if it doesn't come, has gone past by now, or the news is too old
    to guess from."""
    if m.enter is None or age > GUESS_S or age >= m.leave:
        return None
    return max(m.enter - age, 0)
