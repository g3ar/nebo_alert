"""Checking and reconciling source points before they are stored.

Sources report the same target under their own ids, sometimes with
garbage: a position outside the map, hours-old "active" targets, a
jump no drone can make. The tracker sits between the sources and the
database: every point is checked, then attached to one of *our*
targets - the one its source id was attached to before, or an active
target another source already reports nearby, or a new one. Only
then is it written. So the database holds our targets, each with the
points every source gave for it.

One tracker runs in one thread (watch.py feeds it from a queue): if
two sources matched targets in parallel, both could create a target
for the same drone at the same moment.

The rules and thresholds are SPEC.md's starting values ("Checking and
matching"), to be tuned on real data.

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
from dataclasses import dataclass, field

from app import db, geo

# A point is accepted only inside this box: Ukraine plus the launch
# areas around it (Kursk, Bryansk, Belgorod, the Black and Azov seas).
LAT_RANGE = (43.0, 54.0)
LON_RANGE = (21.0, 42.0)
MAX_AGE_S = 30 * 60   # older points are no news: dropped
FUTURE_S = 60         # clocks differ a little; more is an error
# The fastest a target of each class can plausibly move, km/h; a point
# implying more than this from the target's last one is an outlier.
# Ballistic missiles (and unknown types) are not checked.
MAX_KMH = {"jet_drone": 600, "piston_drone": 600, "drone": 600,
           "cruise": 1000, "bomb": 1000}
# Positions are approximate (a few km, a settlement's centre), so a
# jump check allows this much on top of the distance the speed allows.
SLACK_KM = 15
# Two sources report the same target if their latest points are this
# close in time and space, and their headings (when both are known)
# differ by less than MATCH_DEG.
MATCH_S = 120
MATCH_KM = 15
MATCH_DEG = 45
# How specific a type is: a more specific report refines the target's
# type (drone -> jet_drone), a vaguer one doesn't spoil it.
RANK = {"unknown": 0, "drone": 1}


def compatible(a, b):
    """Can types a and b be one target? 'unknown' fits anything,
    'drone' fits any drone; otherwise they must be equal."""
    drones = {"drone", "jet_drone", "piston_drone"}
    return a == b or "unknown" in (a, b) or \
        ("drone" in (a, b) and {a, b} <= drones)


def refine(old, new):
    """The target's type after a source reported new."""
    return new if RANK.get(new, 2) > RANK.get(old, 2) else old


def angle(a, b):
    """The difference of two headings, 0-180 degrees."""
    return abs((a - b + 180) % 360 - 180)


@dataclass
class Target:
    """What the tracker keeps in memory about one of our targets."""
    type: str
    last: tuple                # (observed_at, lat, lon, heading)
    seen: dict = field(default_factory=dict)  # source -> its latest time


class Tracker:
    """Checks points, attaches them to our targets, writes them."""

    def __init__(self, conn, now):
        """Restore the targets of the last MAX_AGE_S from the database,
        so a restart keeps attaching points to the same targets."""
        self.conn = conn
        self.targets = {}  # our id -> Target
        # (source, source id) -> (our id, the latest time it sent); our
        # id is None while all its points were rejected.
        self.links = {}
        types = db.recent_targets(conn, now - MAX_AGE_S)
        for tid, rows in db.target_points(conn, now - MAX_AGE_S).items():
            if tid not in types:
                continue
            t = Target(types[tid][0], rows[-1][:4])
            for when, _, _, _, source, sid in rows:
                t.seen[source] = when
                self.links[(source, sid)] = (tid, when)
            self.targets[tid] = t

    def sane(self, p, received_at):
        """Why point p is rejected on its own, or None if it is fine."""
        if not (LAT_RANGE[0] <= p.lat <= LAT_RANGE[1]
                and LON_RANGE[0] <= p.lon <= LON_RANGE[1]):
            return "outside the map"
        if p.observed_at < received_at - MAX_AGE_S:
            return "too old"
        if p.observed_at > received_at + FUTURE_S:
            return "in the future"
        return None

    def jump(self, t, p):
        """True if p is farther from the target's last point than its
        class can fly in the time between them."""
        vmax = MAX_KMH.get(refine(t.type, p.type))
        if vmax is None:
            return False
        when, lat, lon, _ = t.last
        hours = abs(p.observed_at - when) / 3600
        return geo.haversine_km(lat, lon, p.lat, p.lon) > \
            vmax * hours + SLACK_KM

    def match(self, source, p):
        """Our active target that p (a new source id) belongs to: the
        nearest one reported by another source, close in time and
        space, of a compatible type and heading; None if there is
        none. A target takes one id per source, unless that source has
        been silent about it for MATCH_S (it lost and found it again).
        """
        best, best_km = None, MATCH_KM
        for tid, t in self.targets.items():
            when, lat, lon, heading = t.last
            if abs(p.observed_at - when) > MATCH_S \
                    or p.observed_at - t.seen.get(source, 0) <= MATCH_S \
                    or not compatible(t.type, p.type):
                continue
            if heading is not None and p.heading is not None \
                    and angle(heading, p.heading) >= MATCH_DEG:
                continue
            km = geo.haversine_km(lat, lon, p.lat, p.lon)
            if km <= best_km:
                best, best_km = tid, km
        return best

    def add(self, source, points, received_at):
        """Check, attach and store one response's points.

        Returns (new, rejected): the number of points stored and
        {reason: count} of those dropped. Points a source already sent
        (no newer than its latest for that id) are skipped silently:
        sources repeat their whole picture on every poll.
        """
        new, rejected = 0, {}
        for p in sorted(points, key=lambda p: p.observed_at):
            tid, latest = self.links.get((source, p.target), (None, 0))
            if p.observed_at <= latest:
                continue
            why = self.sane(p, received_at)
            if why is None and tid is not None \
                    and self.jump(self.targets[tid], p):
                why = "impossible jump"
            if why is not None:
                rejected[why] = rejected.get(why, 0) + 1
                # Remember it as sent, so the next poll repeating it
                # neither counts it again nor gets it in.
                self.links[(source, p.target)] = (tid, p.observed_at)
                continue
            if tid is None:
                tid = self.match(source, p)
            if tid is None:
                tid = db.new_target(self.conn, p.type, p.observed_at)
                self.targets[tid] = Target(p.type, p[2:])
            t = self.targets[tid]
            t.type = refine(t.type, p.type)
            if p.observed_at >= t.last[0]:
                t.last = (p.observed_at, p.lat, p.lon, p.heading)
            t.seen[source] = p.observed_at
            self.links[(source, p.target)] = (tid, p.observed_at)
            db.add_point(self.conn, tid, source, p, received_at)
            db.update_target(self.conn, tid, t.type, t.last[0])
            new += 1
        self.forget(received_at)
        self.conn.commit()
        return new, rejected

    def forget(self, now):
        """Drop from memory what can no longer match, and from the
        database what is older than a day (db.prune)."""
        old = now - MAX_AGE_S
        self.targets = {i: t for i, t in self.targets.items()
                        if t.last[0] >= old}
        self.links = {k: v for k, v in self.links.items()
                      if v[1] >= old}
        db.prune(self.conn, now)
