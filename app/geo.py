"""Distances and directions on the Earth's surface.

Two ways to measure, for two jobs: haversine_km() for an exact
distance between two places (how far a threat is, which city is
nearest), to_km() for a flat east/north map around home, where a
threat's motion becomes straight lines (motion.py). The rest turns
directions into words and arrows for the screen.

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

# Mean Earth radius. Treating the Earth as a sphere errs by up to ~0.5 %,
# far below what matters here: home's circle is 10 km and the
# positions in threat reports are much rougher than that.
EARTH_RADIUS_KM = 6371.0


def haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle (shortest over the surface) distance, km.

    The haversine form stays accurate for short distances too, where
    the simpler spherical law of cosines loses precision.
    """
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = (math.sin(dp / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2)
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


# Eight directions, clockwise from north, 45 degrees apart: where a
# threat is relative to a town ("12 km NE of ...").
COMPASS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
# The same eight directions as arrows pointing the way a threat flies:
# one flying from the north (heading S) is drawn as a down arrow.
ARROWS = "\u2191\u2197\u2192\u2198\u2193\u2199\u2190\u2196"


def to_km(lat0, lon0, lat, lon):
    """(east, north) km of a point from (lat0, lon0) on a flat map.

    An equirectangular projection centred on the home point: within a
    few hundred km it errs by well under a percent, far less than the
    positions themselves, and it turns motion into plain x/y lines.
    """
    k = math.pi / 180 * EARTH_RADIUS_KM
    return ((lon - lon0) * k * math.cos(math.radians(lat0)),
            (lat - lat0) * k)


def bearing(east, north):
    """Direction of the vector (east, north), degrees clockwise from
    north, 0 <= result < 360."""
    return math.degrees(math.atan2(east, north)) % 360


def angle(a, b):
    """The difference of two headings, 0-180 degrees."""
    return abs((a - b + 180) % 360 - 180)


def compass(deg):
    """The 8-point compass name of a direction in degrees."""
    return COMPASS[round(deg / 45) % 8]


def arrow(deg):
    """The arrow of a heading in degrees, one of eight: \u2191 for north,
    \u2192 for east and so on."""
    return ARROWS[round(deg / 45) % 8]
