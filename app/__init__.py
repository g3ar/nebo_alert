"""nebo_alert - personal early warning for fast air threats.

The goal (see SPEC.md): a loud push only when a jet Shahed, a cruise or
a ballistic missile is actually heading for one location, instead of
reacting to every siren.

What exists: a local gazetteer of Ukrainian cities and towns (names
to places); `watch`, which polls the threat sources, reconciles their
observations into our threats and shows those around home, beeping
when one is about to reach it; and `heatmap`, which ranks the cities
by the threats around them now.

Words used everywhere (SPEC.md, "Terms"): a *threat* is what flies (a
drone, a missile); an *observation* is one report of where a threat
was at a moment; a *target* is where a threat flies on the ground;
*home* is the settlement watched for. A *source* is a volunteer map we
poll (NEPTUN, mapa.ua); it has its own ids for threats, we have ours.

How a threat travels through the code, from a source to the screen:

    sources/   every 30 s a poller fetches a source and reads its
               response into Observation tuples (one per position)
    watch.py   pollers put them on a queue; one writer thread takes
               them in order and hands them to the tracker
    tracker.py checks each observation (inside the map? fresh? a jump
               no drone can make?), drops a source re-dating a spot it
               gave before, and attaches the rest to one of *our*
               threats, the same drone across sources
    db.py      the threats and observations are stored in SQLite
               (table threats, table observations), kept for a day
    view.py    every 5 s the screen reads the last minutes back and,
               for each threat within 300 km of home, asks motion.py
               where it is going
    motion.py  a straight line through its recent positions: speed,
               heading, whether it comes "to you", and the eta
    view.py    draws the table, colours the rows, decides when to beep

The gazetteer is built once (`init`): gazetteer.py downloads the
OpenStreetMap extract (net.py), osm.py reads cities, towns and admin
areas from it, db.py writes them. search.py then finds a settlement by
name (for home) or the one nearest to a point (to say where a threat
is); tree.py and picker.py show the matches to choose from.

How the code in app/ is laid out (read in this order):

    cli.py        the `nebo_alert` command: init, locate, distance, watch,
                  heatmap
    gazetteer.py  what `init` does: download, read, write, report
    net.py        network calls: retries 1..128 s, resumable download
    osm.py        reading the OpenStreetMap extract (.osm.pbf)
    db.py         the SQLite database: schema, writing, name form
    search.py     finding settlements: by name, nearest to a point
    tree.py       showing results as a region > district > community tree
    picker.py     interactive search over that tree in a terminal
    geo.py        distances on the Earth's surface
    sources/      threat sources: fetching, reading into observations
    tracker.py    checking observations, reconciling them into threats
    motion.py     speed, heading, course, time to reach home
    view.py       the live screen of `watch`, when to beep
    watch.py      threads: pollers, the writer, the screen
    heat.py       the heatmap: cities ranked by threats around them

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

# The project version, bumped by hand (see AGENTS.md, "Versioning").
__version__ = "1.0.0"
