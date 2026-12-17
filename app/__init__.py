"""nebo_alert - personal early warning for fast air threats.

The goal (see SPEC.md): a loud push only when a jet Shahed, a cruise or
a ballistic missile is actually heading for one location, instead of
reacting to every siren.

What exists: a local gazetteer of Ukrainian settlements (names to
places), and `watch`, which polls the threat sources, reconciles
their observations into our threats and shows those nearest to home,
beeping when one is about to reach it.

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
__version__ = "0.1.0"
