"""How a target moves: speed, heading, closing in or not.

The motion vector is a least-squares line through the target's points
of the last minutes (SPEC.md, "Processing"), not the step between its
last two points: positions are rough, and one bad point would swing a
two-point vector anywhere. With a single point there is nothing to
measure; then the heading a source gave, if any, still says whether
the target is coming closer.

Positions are projected to km around the home point (geo.to_km), so
the maths is plain lines on a flat map.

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

WINDOW_S = 10 * 60  # the regression uses the points of the last 10 min
MIN_SPAN_S = 30     # points closer in time than this measure nothing
# Below this speed the "motion" is the scatter of rough positions of a
# target that the sources keep placing at one settlement: no heading.
STILL_KMH = 20


@dataclass
class Motion:
    """A target's motion as far as its points tell."""
    east: float                 # its latest position, km from home
    north: float
    speed: Optional[float]      # km/h, measured; None if unknown
    heading: Optional[float]    # degrees from north; None if unknown
    closing: Optional[bool]     # coming closer to home; None if unknown

    @property
    def distance(self):
        """Distance from home, km."""
        return math.hypot(self.east, self.north)


def slope(ts, vs):
    """Least-squares slope of values vs against times ts."""
    mt, mv = sum(ts) / len(ts), sum(vs) / len(vs)
    var = sum((t - mt) ** 2 for t in ts)
    return sum((t - mt) * (v - mv) for t, v in zip(ts, vs)) / var


def motion(home_lat, home_lon, rows):
    """The Motion of a target from its points.

    rows: [(observed_at, lat, lon, heading, ...)] in time order, as
    db.target_points gives them.
    """
    last = rows[-1]
    recent = [r for r in rows if r[0] >= last[0] - WINDOW_S]
    east, north = geo.to_km(home_lat, home_lon, last[1], last[2])
    speed = heading = None
    ts = [r[0] for r in recent]
    if ts[-1] - ts[0] >= MIN_SPAN_S:
        xy = [geo.to_km(home_lat, home_lon, r[1], r[2]) for r in recent]
        ve = slope(ts, [p[0] for p in xy])  # km/s
        vn = slope(ts, [p[1] for p in xy])
        speed = math.hypot(ve, vn) * 3600
        if speed >= STILL_KMH:
            heading = geo.bearing(ve, vn)
    else:
        # Nothing to measure: the latest heading a source gave.
        heading = next((r[3] for r in reversed(recent)
                        if r[3] is not None), None)
    closing = None
    if heading is not None:
        h = math.radians(heading)
        # Moving against the home -> target vector means closing in.
        closing = east * math.sin(h) + north * math.cos(h) < 0
    return Motion(east, north, speed, heading, closing)
