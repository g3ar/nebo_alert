"""Checking and reconciling source observations before they are stored.

Sources report the same threat under their own ids, sometimes with
garbage: a position outside the map, hours-old "active" threats, a
jump no drone can make. A threat staying on one spot is not garbage:
Shaheds circle before they strike (see motion.py, "holding").
The tracker sits between the sources and the database: every
observation is checked, then attached to one of *our* threats - the
one its source id was attached to before, or an active threat another
source already reports nearby, or a new one. Only then is it written.
So the database holds our threats, each with the observations every
source gave for it.

One tracker runs in one thread (watch.py feeds it from a queue): if
two sources matched threats in parallel, both could create a threat
for the same drone at the same moment.

A source sending again the very spot it gave last time (NEPTUN does
it for minutes, up to hours) adds no observation: it only says the
threat is still reported, so only its last_seen moves on. Stored,
each repeat would make an old position look fresh.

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

from app import db, geo, motion

# An observation is accepted only inside this box: Ukraine plus the launch
# areas around it (Kursk, Bryansk, Belgorod, the Black and Azov seas).
LAT_RANGE = (43.0, 54.0)
LON_RANGE = (21.0, 42.0)
MAX_AGE_S = 30 * 60   # older observations are no news: dropped
FUTURE_S = 60         # clocks differ a little; more is an error
# Positions are approximate (a few km, a settlement's centre), so a
# jump check allows this much on top of the distance the speed allows.
SLACK_KM = 15
# Two sources report the same threat if their latest observations are this
# close in time and space, and their headings (when both are known)
# differ by less than MATCH_DEG.
MATCH_S = 120
MATCH_KM = 15
MATCH_DEG = 45
# How specific a type is: a more specific report refines the threat's
# type (drone -> jet_drone), a vaguer one doesn't spoil it.
RANK = {"unknown": 0, "drone": 1}


def compatible(a, b):
    """Can types a and b be one threat? 'unknown' fits anything,
    'drone' fits any drone; otherwise they must be equal."""
    drones = {"drone", "jet_drone", "piston_drone"}
    return a == b or "unknown" in (a, b) or \
        ("drone" in (a, b) and {a, b} <= drones)


def refine(old, new):
    """The threat's type, old, after a source called it new: the more
    specific one wins (NEPTUN's "drone" and mapa.ua's "jet_drone" make
    a jet_drone), and a vaguer report never spoils a known type."""
    return new if RANK.get(new, 2) > RANK.get(old, 2) else old


@dataclass
class Threat:
    """What the tracker keeps in memory about one of our threats: just
    enough to check a new observation against it (the jump check) and
    to match another source's new id to it. The database has the rest.
    """
    type: str
    last: tuple                # (observed_at, lat, lon, heading) of
                               # its latest stored observation
    seen: dict = field(default_factory=dict)  # source -> its latest time,
                                              # repeats included

    @property
    def latest(self):
        """When a source last reported it, repeats included."""
        return max(self.seen.values(), default=self.last[0])


class Tracker:
    """The gate between the sources and the database.

    For each observation it decides: garbage (rejected and counted),
    a repeat (skipped), or news, and then which of our threats it
    belongs to: the one its source id was linked to, an active threat
    another source reports nearby, or a new one. Only then is it
    written. It remembers the last MAX_AGE_S of threats and links, so
    a restart picks up where it left off.
    """

    def __init__(self, conn, now):
        """Restore the threats of the last MAX_AGE_S from the database,
        so a restart keeps attaching observations to the same threats."""
        self.conn = conn
        self.threats = {}  # our id -> Threat
        # (source, source id) -> (our id, the latest time it sent, the
        # spot (lat, lon, heading) of its latest stored observation);
        # our id and spot are None while all its observations were
        # rejected.
        self.links = {}
        types = db.recent_threats(conn, now - MAX_AGE_S)
        for tid, rows in db.threat_observations(conn, now - MAX_AGE_S).items():
            if tid not in types:
                continue
            t = Threat(types[tid][0], rows[-1][:4])
            for when, lat, lon, heading, source, sid in rows:
                t.seen[source] = when
                self.links[(source, sid)] = (tid, when, (lat, lon, heading))
            self.threats[tid] = t

    def sane(self, p, received_at):
        """Why observation p is garbage on its own, without looking at any
    threat: outside the map, too old to be news, or from the future
    (clocks differ, but not by minutes). None if it is fine."""
        if not (LAT_RANGE[0] <= p.lat <= LAT_RANGE[1]
                and LON_RANGE[0] <= p.lon <= LON_RANGE[1]):
            return "outside the map"
        if p.observed_at < received_at - MAX_AGE_S:
            return "too old"
        if p.observed_at > received_at + FUTURE_S:
            return "in the future"
        return None

    def jump(self, t, p):
        """True if p is farther from the threat's last observation than its
        class can fly in the time between them."""
        vmax = motion.MAX_KMH.get(refine(t.type, p.type))
        if vmax is None:
            return False
        when, lat, lon, _ = t.last
        hours = abs(p.observed_at - when) / 3600
        return geo.haversine_km(lat, lon, p.lat, p.lon) > \
            vmax * hours + SLACK_KM

    def match(self, source, p):
        """Our active threat that p (a new source id) belongs to: the
        nearest one reported by another source, close in time and
        space, of a compatible type and heading; None if there is
        none. A threat takes one id per source, unless that source has
        been silent about it for MATCH_S (it lost and found it again).
        """
        best, best_km = None, MATCH_KM
        for tid, t in self.threats.items():
            _, lat, lon, heading = t.last
            # Still reported counts, moved or not: a source repeating
            # one spot still says the threat is there.
            if abs(p.observed_at - t.latest) > MATCH_S \
                    or p.observed_at - t.seen.get(source, 0) <= MATCH_S \
                    or not compatible(t.type, p.type):
                continue
            if heading is not None and p.heading is not None \
                    and geo.angle(heading, p.heading) >= MATCH_DEG:
                continue
            km = geo.haversine_km(lat, lon, p.lat, p.lon)
            if km <= best_km:
                best, best_km = tid, km
        return best

    def add(self, source, observations, received_at):
        """Check, attach and store one response's observations.

        Returns (new, rejected): the number of observations stored and
        {reason: count} of those dropped. Observations a source already sent
        (no newer than its latest for that id) are skipped silently:
        sources repeat their whole picture on every poll.

        A newer observation at the very spot the source gave last time
        is no news of motion either: NEPTUN keeps re-dating one spot for
        minutes, up to hours, while it still lists the threat. Stored,
        it would make an old position look fresh (and a standing threat
        look as if it had just set off again on its course). It only
        says the threat is still reported: its last_seen moves on, no
        observation is stored.
        """
        new, rejected = 0, {}
        for p in sorted(observations, key=lambda p: p.observed_at):
            key = (source, p.threat)
            tid, latest, spot = self.links.get(key, (None, 0, None))
            if p.observed_at <= latest:
                continue
            why = self.sane(p, received_at)
            if why is None and tid is not None \
                    and spot == (p.lat, p.lon, p.heading):
                self.still(tid, key, p.observed_at)
                continue
            if why is None and tid is not None \
                    and self.jump(self.threats[tid], p):
                why = "impossible jump"
            if why is not None:
                rejected[why] = rejected.get(why, 0) + 1
                # Remember it as sent, so the next poll repeating it
                # neither counts it again nor gets it in.
                self.links[key] = (tid, p.observed_at, spot)
                continue
            if tid is None:
                tid = self.match(source, p)
            if tid is None:
                tid = db.new_threat(self.conn, p.type, p.observed_at)
                self.threats[tid] = Threat(p.type, p[2:])
            t = self.threats[tid]
            t.type = refine(t.type, p.type)
            if p.observed_at >= t.last[0]:
                t.last = (p.observed_at, p.lat, p.lon, p.heading)
            t.seen[source] = p.observed_at
            self.links[key] = (tid, p.observed_at, (p.lat, p.lon, p.heading))
            db.add_observation(self.conn, tid, source, p, received_at)
            db.update_threat(self.conn, tid, t.type, t.latest)
            new += 1
        self.forget(received_at)
        self.conn.commit()
        return new, rejected

    def still(self, tid, key, when):
        """A source (key: source, its id) reported threat tid again at
        when, on the spot it gave last time: still there, not moved."""
        t = self.threats[tid]
        t.seen[key[0]] = when
        self.links[key] = (tid, when, self.links[key][2])
        db.update_threat(self.conn, tid, t.type, t.latest)

    def forget(self, now):
        """Drop from memory what can no longer match, and from the
        database what is older than a day (db.prune)."""
        old = now - MAX_AGE_S
        self.threats = {i: t for i, t in self.threats.items()
                        if t.latest >= old}
        self.links = {k: v for k, v in self.links.items()
                      if v[1] >= old}
        db.prune(self.conn, now)
