"""How a threat moves: speed, heading, and where that takes it.

The motion vector is a least-squares line through the threat's
observations of the last minutes (SPEC.md, "Processing"), not the step
between its last two: positions are rough, and one bad observation
would swing a two-point vector anywhere. With a single observation
there is nothing to measure; then the heading a source gave, if any,
still says where the threat is going, at the typical speed of its
type.

Where that takes it: the line is extended straight ahead, and two
circles around home say what it means while the threat still closes
in. The course is "to you" when the line enters the circle of
REACH_KM, so the threat will be overhead (positions are rough to
about that much); "near" when it only enters the circle of COMING_KM,
passing by at Motion.miss km; "passing" when it misses both. Once the
line has taken it by its closest point it is "passed", and a threat
already past that point flies "away". The times it enters and leaves
the REACH_KM circle count from its latest observation, so whatever
the sources lag behind is already spent from them; arrival() turns
them into the time left now.

A threat a source keeps on one spot is "holding" too (motion(),
still): whatever heading the source repeats, it isn't going there.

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
# Observations spanning less time than this measure nothing: positions
# are rough (a settlement's centre, two sources placing one Shahed ~10
# km apart), and in 3 min a Shahed covers ~9 km, about that much. Over
# a shorter span the line through them is the scatter, not the flight
# (a piston Shahed came out at ~500 km/h over 54 s).
MIN_SPAN_S = 3 * 60
# Below this speed the "motion" is the scatter of rough positions of a
# threat that the sources keep placing at one settlement: neither speed
# nor heading.
STILL_KMH = 20
# Standing like that for this long is "holding": Shaheds circle near a
# town before they strike, and channels keep posting "over X", which the
# sources put at X's centre each time. Shorter, it is just unknown. A
# source repeating the very same spot for this long holds it too.
HOLD_S = 3 * 60
REACH_KM = 10  # the line passing this close to home reaches it
# The line passing this close to home: the threat is coming this way.
# Far wider than REACH_KM: a Shahed passing 50 km off may turn, and
# whoever watches wants to see it before it is overhead.
COMING_KM = 100
COMING = ("to you", "near")  # the courses of a threat coming this way
# The slowest a threat of each class flies, km/h. A measured speed
# between STILL_KMH and this is no flight either: a source that kept
# a Shahed on one spot for minutes, then moved it, came out at 43 km/h.
MIN_KMH = {"jet_drone": 250, "piston_drone": 100, "drone": 100,
           "cruise": 400, "bomb": 150}
# The fastest a threat of each class can plausibly move, km/h. A
# measured speed above it is the scatter, not the flight; the tracker
# takes an observation implying more than it as an outlier. A "drone"
# whose engine is unknown may be a jet. Ballistic missiles (and
# unknown types) are not checked.
MAX_KMH = {"jet_drone": 600, "piston_drone": 250, "drone": 600,
           "cruise": 1000, "bomb": 1000}
# The speed assumed when only a source's heading is known, km/h, by
# type. Types not listed (ballistic, unknown) get no arrival time.
TYPICAL_KMH = {"drone": 185, "piston_drone": 185, "jet_drone": 500,
               "cruise": 800, "bomb": 400}


@dataclass
class Motion:  # pylint: disable=too-many-instance-attributes
    # One plain record of what the observations tell; splitting it would only
    # scatter fields that are always read together.
    """Where a threat is relative to home and where its line takes it,
    as of its latest observation. Positions are in km east and north
    of home on a flat map (geo.to_km); times count from that latest
    observation, so the caller subtracts the age of the news
    (arrival(), course_now()). Unknown parts are None: no heading, no
    course; no speed, no times."""
    east: float                 # its latest position, km from home
    north: float
    speed: Optional[float]      # km/h, measured; None if unknown
    heading: Optional[float]    # degrees from north; None if unknown
    course: Optional[str]       # "to you" (within REACH_KM), "near"
                                # (within COMING_KM), "passing",
                                # "away", "holding" (standing for
                                # HOLD_S); None if heading unknown
    enter: Optional[float]      # s after its latest observation when it comes
    leave: Optional[float]      # within REACH_KM of home and leaves
                                # again; None if it doesn't or the
                                # speed is unknown
    closest: Optional[float] = None  # s after its latest observation
                                # when a threat "to you" or "near"
                                # passes closest; None otherwise or
                                # if the speed is unknown

    @property
    def distance(self):
        """Distance from home, km."""
        return math.hypot(self.east, self.north)

    @property
    def miss(self):
        """How close to home the line passes, km; None if the heading
        is unknown."""
        if self.heading is None:
            return None
        past = along(self.east, self.north, self.heading)
        return math.sqrt(max(self.distance ** 2 - past ** 2, 0))


def slope(ts, vs):
    """Least-squares slope of values vs against times ts: the speed
    along one axis that fits all the points best, so one bad position
    moves it a little instead of anywhere. ts must not all be equal
    (measure() makes sure they span MIN_SPAN_S)."""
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
    """What a heading means for home, while the threat closes in: "to
    you" if its line passes within REACH_KM, "near" within COMING_KM,
    "passing" otherwise; "away" once it is past its closest point;
    None when the heading is unknown."""
    if heading is None:
        return None
    if along(east, north, heading) >= 0:
        return "away"
    if reach(east, north, heading):
        return "to you"
    if reach(east, north, heading, COMING_KM):
        return "near"
    return "passing"


def measure(home_lat, home_lon, recent, type_=None):
    """(speed km/h, heading, holding) from the recent rows of a threat
    of type type_; speed and heading may be None; holding is True for
    a threat that has stood on one spot for HOLD_S. With nothing to
    measure, or a measured speed impossible for the type (outside
    MIN_KMH..MAX_KMH), the heading is the latest one a source gave."""
    ts = [r[0] for r in recent]
    told = None, next((r[3] for r in reversed(recent)
                       if r[3] is not None), None), False
    if ts[-1] - ts[0] < MIN_SPAN_S:
        return told
    xy = [geo.to_km(home_lat, home_lon, r[1], r[2]) for r in recent]
    ve = slope(ts, [p[0] for p in xy])  # km/s
    vn = slope(ts, [p[1] for p in xy])
    speed = math.hypot(ve, vn) * 3600
    if speed < STILL_KMH:
        # "~0 km/h" would claim a measurement; standing is the news.
        return None, None, ts[-1] - ts[0] >= HOLD_S
    if not MIN_KMH.get(type_, 0) <= speed <= MAX_KMH.get(type_, math.inf):
        return told  # the scatter again, over a longer span
    return speed, geo.bearing(ve, vn), False


def motion(home_lat, home_lon, rows, type_=None, still=0):
    """The Motion of a threat from its observations.

    rows: [(observed_at, lat, lon, heading, ...)] in time order, as
    db.threat_observations gives them; type_ picks the typical speed when
    there is a heading but nothing to measure the speed from; still: s
    a source has kept reporting it on its latest spot since then
    (threats.last_seen minus the latest observation). Kept there for
    HOLD_S, it is "holding", whatever heading the source repeats with
    it: a jet drone stood "flying at home" 116 km off for 47 min.
    """
    last = rows[-1]
    east, north = geo.to_km(home_lat, home_lon, last[1], last[2])
    if still >= HOLD_S:
        speed, heading, holding = None, None, True
    else:
        speed, heading, holding = measure(
            home_lat, home_lon,
            [r for r in rows if r[0] >= last[0] - WINDOW_S], type_)
    way = "holding" if holding else course(east, north, heading)
    return Motion(east, north, speed, heading, way,
                  *times(east, north, heading, way,
                         speed or TYPICAL_KMH.get(type_)))


def times(east, north, heading, way, kmh):
    """(enter, leave, closest) of a Motion: s after the observation
    east, north km from home until the threat enters the circle of
    REACH_KM and leaves it, and until a threat on course way passes
    closest if way is "to you" or "near"; None for what the line or
    the speed kmh (None: unknown) doesn't tell."""
    if heading is None or not kmh:
        return None, None, None
    span = reach(east, north, heading)
    enter, leave = ((km / kmh * 3600 for km in span) if span
                    else (None, None))
    closest = (-along(east, north, heading) / kmh * 3600
               if way in COMING else None)
    return enter, leave, closest


def course_now(m, age):
    """The course of Motion m now, its latest observation age s old: as at
    that observation, but "passed" once the line has taken it by its
    closest point to home (when the speed says when)."""
    if m.course in COMING and m.closest is not None and age >= m.closest:
        return "passed"
    return m.course


def arrival(m, age):
    """Seconds left now until Motion m, whose latest observation is age s
    old, comes within REACH_KM of home: 0 if it is there already; None
    if it doesn't come or has gone past by now.

    No limit on how old the news may be: the eta is a rough figure
    anyway (a drone dives under the radars or circles, and nobody
    knows where it is exactly), so it lives as long as the threat's
    row (view.HIDE_S without a report) and is recounted with every
    new position.

    Latest seen within REACH_KM, it is there ("now") wherever its line
    would take it meanwhile: sources place a threat "over" a town at
    its centre, and a cruise missile's line leaves the circle in under
    a minute, which made "now" blink on and off between
    observations."""
    if m.distance <= REACH_KM:
        return 0
    if m.enter is None or age >= m.leave:
        return None
    return max(m.enter - age, 0)
