"""Reading settlements and admin areas from an OpenStreetMap extract.

An .osm.pbf file holds every object of the map: nodes (points), ways
(lines) and relations (groups, e.g. a boundary made of many ways). We
need only two kinds of them:

- settlement nodes: tag place=city|town|village|hamlet, a name and the
  admin code (tag katotth, the Ukrainian codifier KATOTTH);
- admin boundary relations: boundary=administrative with the same kind
  of code, which give the names of regions, districts and communities.

The admin code makes polygons unnecessary: it already says where a
settlement belongs. UA + region(2) + district(2) + community(3) + ...,
e.g. UA12 / UA1202 / UA1202001 are prefixes of every settlement code in
that region / district / community.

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
import re

import osmium
from rich import get_console
from rich.progress import (Progress, SpinnerColumn, TextColumn,
                           TimeElapsedColumn)

PLACES = {"city", "town", "village", "hamlet"}  # suburbs etc. are skipped
# Where a settlement's names can be: the official one first, then old
# and alternative ones, so a post that uses a city's pre-2016 name still
# finds the city. A tag may hold several names separated by ';'.
NAME_KEYS = ("name", "name:uk", "old_name", "old_name:uk",
             "alt_name", "alt_name:uk")
# OSM admin_level of each area level -> length of its admin code prefix:
# region 'UA12', district 'UA1202', community 'UA1202001'.
LEVELS = {"4": 4, "6": 6, "7": 9}
# Latin alt_names in OSM are random transliterations (gadiach, gadyach
# ...): they only produce chance matches, so we keep names
# that have at least one Cyrillic letter.
CYRILLIC = re.compile("[\u0400-\u04ff]")

console = get_console()


def node_place(tags, location):
    """A settlement node as (name, type, lat, lon, admin code, names).

    names is the set of all its name variants, as written in OSM.
    Returns None if the node has no name, no admin code or no valid
    location: without a code we can't place it in the tree.
    """
    name = tags.get("name:uk") or tags.get("name")
    code = tags.get("katotth")
    if not name or not code or not location.valid():
        return None
    names = {v.strip() for k in NAME_KEYS
             for v in tags.get(k, "").split(";") if CYRILLIC.search(v)}
    return name, tags["place"], location.lat, location.lon, code, names


def read_pbf(path):
    """Read the extract in one pass.

    Returns (areas, places, skipped):
    - areas maps an admin code prefix to a name, e.g. 'UA12' -> region;
    - places is a list of node_place() tuples;
    - skipped counts nodes left out: 'no_code' (no name, code or
      location) and 'dup_code' (a second node with an already seen
      code: OSM has a few settlements mapped twice; the first wins).
    """
    areas, places = {}, []
    skipped = {"no_code": 0, "dup_code": 0}
    seen = set()  # admin codes already taken
    # The filter runs inside the C++ reader and drops objects without
    # these tags before Python sees them; that keeps one pass over the
    # whole country at seconds instead of minutes.
    # Justification: pyosmium is a C extension pylint can't introspect.
    # pylint: disable-next=c-extension-no-member
    keys = osmium.filter.KeyFilter("place", "boundary")
    fp = osmium.FileProcessor(path, osmium.osm.NODE | osmium.osm.RELATION)
    cols = (SpinnerColumn(),
            TextColumn("reading map: {task.fields[n]} settlements"),
            TimeElapsedColumn())
    with Progress(*cols, console=console) as progress:
        task = progress.add_task("read", n=0)
        for o in fp.with_filter(keys):
            t = o.tags
            if o.is_node():
                if t.get("place") not in PLACES:
                    continue
                place = node_place(t, o.location)
                if place is None:
                    skipped["no_code"] += 1
                elif place[4] in seen:
                    skipped["dup_code"] += 1
                else:
                    seen.add(place[4])
                    places.append(place)
                    if len(places) % 500 == 0:  # redraw now and then
                        progress.update(task, n=len(places))
            elif o.is_relation():
                n, code = LEVELS.get(t.get("admin_level")), t.get("katotth")
                if t.get("boundary") == "administrative" and code and n:
                    areas[code[:n]] = t.get("name:uk") or t.get("name")
        progress.update(task, n=len(places))
    return areas, places, skipped
