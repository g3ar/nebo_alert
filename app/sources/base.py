"""The common part of every threat source: class Source.

Every source has its own format. A subclass of Source knows only its
own: its URL, how its type words map to our classes (TYPES) and how to
read its response into observations (parse). Everything else - fetching
with retries, classifying, warning about unknown types once - lives
here, so a new source is one small class in its own module.

Only normalized observations are stored (table `observations`, SPEC.md "Live
data"): what threatens home is computed from the database, never from
a raw response. Sources are not reconciled here either: each keeps its own
threat ids, and matching the same threat across sources is the
analysis step's job, so a wrong match can be fixed by changing a rule
and recomputing, not by repairing stored data.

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
from datetime import datetime
from typing import NamedTuple, Optional

from rich import get_console

from app import net

console = get_console()


class Observation(NamedTuple):
    """One normalized observation of a threat (a row of `observations`,
    without the source name and the time we received it): where the
    source says the threat was at a moment. A source's response gives
    one or more per threat; tracker.py decides which threat of ours
    each belongs to."""
    threat: str       # the source's own id of the threat, not ours
    type: str         # our class (Source.TYPES), not the source's word
    observed_at: int  # unix time the threat was there, by the source
    lat: float
    lon: float
    heading: Optional[float]  # degrees from north where it flies;
                              # None if the source doesn't say


def unix(iso):
    """Unix time of an ISO 8601 UTC string such as
    '2026-12-17T04:53:20Z' (Python 3.10 doesn't read the 'Z')."""
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00"))
               .timestamp())


class Source:
    """A threat source: fetch its response, turn it into observations.

    Subclasses set:
    - name  -- short name, stored in observations.source;
    - url   -- what to fetch, once per round;
    - TYPES -- the source's type word -> our class: jet_drone,
               piston_drone, drone (a Shahed whose engine the source
               doesn't say), cruise, ballistic, bomb, unknown; None =
               not a threat we watch, not stored;
    and implement parse().
    """
    name = ""
    url = ""
    TYPES = {}

    def __init__(self, centres):
        """centres: normalized region name -> (lat, lon) of its centre
        (db.area_centres), for signals that name only a region."""
        self.centres = centres
        self.warned = set()  # unknown type words already reported

    @property
    def host(self):
        """The host name, shown next to the source's data."""
        return self.url.split("/")[2]

    def classify(self, word):
        """Our class for the source's type word.

        A word we don't know is stored as 'unknown' and reported once
        per run, not every 30 s: a new kind of threat must not vanish
        silently, nor flood the screen.
        """
        if word in self.TYPES:
            return self.TYPES[word]
        if word not in self.warned:
            self.warned.add(word)
            console.print(f"[yellow]{self.host}: unknown type {word!r}, "
                          "stored as 'unknown'[/]")
        return "unknown"

    def parse(self, data):
        """Read the decoded JSON response into a list of Observation: each
    source implements it for its own format. Map the type word with
    classify(), skip what TYPES maps to None and threats the source
    no longer reports as active; leave checking to the tracker."""
        raise NotImplementedError

    def observations(self):
        """Fetch the response (with retries) and read it into observations.

        Raises requests.RequestException if the source stays down, and
        KeyError, TypeError or ValueError if its format changed.
        """
        return self.parse(net.get_json(self.url))
