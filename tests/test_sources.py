"""Tests of the threat sources (sources/): reading responses shaped like
the real ones into observations.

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
from app import db
from app.sources import Mapa, Neptun, Observation
from tests.common import T0


# Shaped like NEPTUN's /api/v1/threats: a drone with a trail, a
# region-only missile (no coordinates: placed at the region's centre), a
# region-only one for a region we don't know (dropped), a resolved
# threat, a reconnaissance drone (not watched) and an unknown type.
NEPTUN = {"threats": [
    {"id": "trk_1", "type": "uav", "status": "active",
     "lat": 50.2, "lon": 30.2, "heading": 90.0,
     "updatedAt": "2026-12-17T04:00:20Z",
     "trail": [{"lat": 50.0, "lon": 30.0, "t": "2026-12-17T04:00:00Z"},
               {"lat": 50.1, "lon": 30.1, "t": "2026-12-17T04:00:10Z"}]},
    {"id": "trk_2", "type": "missile", "status": "active",
     "areaOnly": True, "region": "Alpha  Region", "lat": 1, "lon": 1,
     "updatedAt": "2026-12-17T04:00:00Z"},
    {"id": "trk_3", "type": "missile", "status": "active",
     "areaOnly": True, "region": "Nowhere", "lat": 1, "lon": 1,
     "updatedAt": "2026-12-17T04:00:00Z"},
    {"id": "trk_4", "type": "uav", "status": "resolved", "lat": 1,
     "lon": 1, "updatedAt": "2026-12-17T04:00:00Z"},
    {"id": "trk_5", "type": "recon", "status": "active", "lat": 1,
     "lon": 1, "updatedAt": "2026-12-17T04:00:00Z"},
    {"id": "trk_6", "type": "laser", "status": "active", "lat": 1,
     "lon": 1, "updatedAt": "2026-12-17T04:00:00Z"},
]}

# Shaped like mapa.ua's /api/v1/current: an active jet drone, a lost
# one and an FPV drone (not watched).
MAPA = {"objects": [
    {"id": 7, "kind": "drone_jet", "status": "active", "lat": 49.0,
     "lon": 36.0, "heading": 200, "last_seen": T0,
     "trail": [[35.0, 50.0, T0 - 60], [36.0, 49.0, T0]]},
    {"id": 8, "kind": "drone_jet", "status": "lost", "lat": 1, "lon": 1,
     "heading": 0, "last_seen": T0},
    {"id": 9, "kind": "drone_fpv", "status": "active", "lat": 1,
     "lon": 1, "heading": 0, "last_seen": T0},
]}


def test_region_centres(conn):
    """Regions with a known centre, by normalized name."""
    assert db.area_centres(conn) == {"alpha region": (50.0, 30.0)}


def test_parse_neptun(conn):
    """Trail and current position; region-only at the centre; the
    rest dropped; unknown types reported."""
    source = Neptun(db.area_centres(conn))
    assert source.parse(NEPTUN) == [
        Observation("trk_1", "drone", T0, 50.0, 30.0, None),
        Observation("trk_1", "drone", T0 + 10, 50.1, 30.1, None),
        Observation("trk_1", "drone", T0 + 20, 50.2, 30.2, 90.0),
        Observation("trk_2", "cruise", T0, 50.0, 30.0, None),
        Observation("trk_6", "unknown", T0, 1, 1, None),
    ]
    assert source.warned == {"laser"}


def test_parse_mapa():
    """Only active watched threats, only the current position."""
    source = Mapa({})
    assert source.parse(MAPA) == [Observation("7", "jet_drone", T0, 49.0, 36.0,
                                        200)]
    assert source.warned == set()
