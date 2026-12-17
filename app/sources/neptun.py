"""NEPTUN (neptun.in.ua): threats with real observation trails.

A volunteer aggregator of ~89 public monitoring channels; documented
REST API, no key, at most one request per 5 s, and it asks for a
visible link to it next to its data (the host is printed with every
line about it).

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
from app.db import norm_name
from app.sources.base import Observation, Source, unix


class Neptun(Source):
    """/api/v1/threats: the threats active now.

    The busiest source: a threat is usually updated every minute or
    two, with a short trail of earlier positions. Two habits matter
    downstream: it often has no heading (about half of its rows), and
    it keeps re-dating one spot for minutes, up to hours, while it
    still lists the threat; the tracker stores such a repeat once.
    """
    name = "neptun"
    url = "https://neptun.in.ua/api/v1/threats"
    TYPES = {
        "uav": "drone",       # no jet/piston split in this feed
        "missile": "cruise",  # ballistic missiles have their own type
        "ballistic": "ballistic",
        "kab": "bomb",
        "unknown": "unknown",
        # Not threats we watch: reconnaissance and FPV drones stay near
        # the front line; a MiG-31K is a launch platform, the missile
        # it launches comes as its own threat.
        "recon": None,
        "fpv": None,  # seen in the feed, though not in its docs
        "mig31k": None,
    }

    def parse(self, data):
        """Only active threats: 'stale' and 'resolved' ones are no
        longer being reported. The trail holds real observations with
        their own times, so every trail observation is kept, plus the
        current position. areaOnly means there are no coordinates at all,
        only a region named ("a missile at Odesa region"), and lat/lon are just
        the middle of the region: such a threat is placed at the
        region's centre city, its potential target (SPEC.md,
        "Processing"), or dropped if the region is unknown to us.
        """
        out = []
        for t in data.get("threats", []):
            type_ = self.classify(t.get("type"))
            if type_ is None or t.get("status") != "active":
                continue
            tid, when = str(t["id"]), unix(t["updatedAt"])
            if t.get("areaOnly"):
                centre = self.centres.get(norm_name(t.get("region") or ""))
                if centre:
                    out.append(Observation(tid, type_, when, *centre, None))
                continue
            for p in t.get("trail") or []:
                out.append(Observation(tid, type_, unix(p["t"]), p["lat"],
                                       p["lon"], None))
            out.append(Observation(tid, type_, when, t["lat"], t["lon"],
                                   t.get("heading")))
        return out
