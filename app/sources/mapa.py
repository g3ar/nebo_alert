"""mapa.ua: the whole current attack, jet and piston drones apart.

A volunteer project, public API without a key, unrestricted for
personal use. It tells jet Shaheds from piston ones, which NEPTUN
doesn't; but its positions are modelled rather than observed, and on
2026-12-17 its "active" threats were up to hours old.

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
from app.sources.base import Observation, Source


class Mapa(Source):
    """/api/v1/current: the active attack and all its objects.

    Updates a threat seldom (about every 10 min, half the time; it
    always gives a heading), so a mapa.ua-only threat may drop off the
    watch screen between its updates and come back with the next.
    """
    name = "mapa"
    url = "https://mapa.ua/api/v1/current"
    TYPES = {
        "drone_jet": "jet_drone",
        "drone_piston": "piston_drone",
        "missile_cruise": "cruise",
        "missile_ballistic": "ballistic",
        "bomb": "bomb",
        "drone_fpv": None,  # front-line drones, not a threat we watch
    }

    def parse(self, data):
        """The response is the whole current attack (~870 KB),
        finished threats included; only active ones are taken. Its
        trail is not a list of observations but a model (points at
        exactly equal steps along a straight line), so only the current
        position is kept, at the time the threat was last seen.
        """
        out = []
        for o in data.get("objects", []):
            type_ = self.classify(o.get("kind"))
            if type_ is None or o.get("status") != "active":
                continue
            out.append(Observation(str(o["id"]), type_, int(o["last_seen"]),
                                   o["lat"], o["lon"], o.get("heading")))
        return out
