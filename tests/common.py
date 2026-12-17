"""Shared data and helpers of the tests.

A tiny gazetteer (AREAS, PLACES, CENTRES) that conftest.py writes into a
temporary database with db.write() itself; its names are Latin on
purpose (AGENTS.md: no Cyrillic literals in the code). T0 is the moment
the threat tests happen at.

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
import io

from rich.console import Console

from app import tracker
from app.sources import Observation

# Admin code prefix -> name, as osm.read_pbf() returns them: two
# regions, two districts of the first, two communities of its north.
AREAS = {
    "UA01": "Alpha region",
    "UA0102": "North district",
    "UA0104": "South district",
    "UA0102001": "Oak community",
    "UA0102003": "Elm community",
    "UA05": "Beta region",
}

# (name, type, lat, lon, admin code, all names), as osm.read_pbf()
# returns them. Three settlements share a name and differ by
# community or region; one is linked only to a district, one only to a
# region (its district is not mapped), one has an unknown code.
PLACES = [
    ("Mykolaivka", "village", 50.0, 30.0, "UA0102001001", ["Mykolaivka"]),
    ("Mykolaivka", "village", 50.1, 30.1, "UA0102003001", ["Mykolaivka"]),
    ("Mykolaivka", "town", 48.0, 35.0, "UA0500000001", ["Mykolaivka"]),
    ("Lyman", "town", 49.0, 37.0, "UA0104000001",
     ["Lyman", "Krasnyi Lyman"]),
    ("Krasnyi Lyman", "village", 48.5, 37.5, "UA0102001002",
     ["Krasnyi-Lyman"]),
    ("Ghost", "hamlet", 0.0, 0.0, "UA9900000001", ["Ghost"]),
]

# Area code prefix -> admin code of its centre, as osm.read_pbf()
# returns them; the last one points at the unknown code, which is not
# written, so that community stays without a centre.
CENTRES = {
    "UA01": "UA0102001001",
    "UA0102001": "UA0102001002",
    "UA0102003": "UA9900000001",
}

T0 = 1797480000  # 2026-12-17T04:00:00Z


def names_of(matches):
    """Sorted (name, type) pairs: matches come in no particular order."""
    return sorted((m.name, m.type) for m in matches)


def text_of(rich_tree):
    """A Rich tree as plain text, wide enough not to wrap."""
    out = Console(file=io.StringIO(), width=200, color_system=None)
    out.print(rich_tree)
    return out.file.getvalue()


def make_tracker(conn, now=T0):
    """A tracker on the small database."""
    return tracker.Tracker(conn, now)


def drone(sid, t, lat, lon, **kw):
    """A source observation of a drone; heading= and type_= are optional."""
    return Observation(sid, kw.get("type_", "drone"), t, lat, lon,
                 kw.get("heading"))
