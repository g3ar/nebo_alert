"""Reading settlements and admin areas from an OpenStreetMap extract.

An .osm.pbf file holds every object of the map: nodes (points), ways
(lines) and relations (groups, e.g. a boundary made of many ways). We
need only two kinds of them:

- settlement nodes: tag place=city|town, a name and the admin code
  (tag katotth, the Ukrainian codifier KATOTTH);
- admin boundary relations: boundary=administrative with the same kind
  of code, which give the names of regions, districts and communities,
  and point at their centre (member role admin_centre).

The admin code makes polygons unnecessary: it already says where a
settlement belongs. UA + region(2) + district(2) + community(3) + ...,
e.g. UA12 / UA1202 / UA1202001 are prefixes of every settlement code in
that region / district / community.

A few settlements have no code (~2 %) and are skipped, except those
that a boundary names as its centre: Simferopol, for one, has no code
in OSM. Such a centre is placed in the deepest area it is the centre
of, and takes that boundary's code, so it sorts into the tree exactly
like the others.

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
from dataclasses import dataclass, field

import osmium
from rich import get_console
from rich.progress import (Progress, SpinnerColumn, TextColumn,
                           TimeElapsedColumn)

# Cities and towns only (a town is also what was an urban-type
# settlement): the ~28 k villages and hamlets were mostly noise - a
# threat "12 km NE of" a village nobody knows says less than the
# nearest town, and a home is watched in a town. Suburbs are skipped.
PLACES = {"city", "town"}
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


@dataclass
class Map:
    """What read_pbf() takes from the extract.

    - areas maps an admin code prefix to a name, e.g. 'UA12' -> region;
    - places is a list of node_place() tuples;
    - centres maps an area's code prefix to the admin code of its
      centre settlement (one of places);
    - skipped counts nodes left out: 'no_code' (no name, code or
      location) and 'dup_code' (a second node with an already seen
      code: OSM has a few settlements mapped twice; the first wins);
    - rescued names the settlements without a code that were kept
      because a boundary names them as its centre.
    """
    areas: dict = field(default_factory=dict)
    places: list = field(default_factory=list)
    centres: dict = field(default_factory=dict)
    skipped: dict = field(
        default_factory=lambda: {"no_code": 0, "dup_code": 0})
    rescued: list = field(default_factory=list)


def node_place(tags, location):
    """A settlement node as (name, type, lat, lon, admin code, names).

    names is the set of all its name variants, as written in OSM; the
    admin code may be None (see read_pbf). Returns None if the node
    has no name or no valid location.
    """
    name = tags.get("name:uk") or tags.get("name")
    code = tags.get("katotth")
    if not name or not location.valid():
        return None
    names = {v.strip() for k in NAME_KEYS
             for v in tags.get(k, "").split(";") if CYRILLIC.search(v)}
    return name, tags["place"], location.lat, location.lon, code, names


def boundary(rel):
    """An admin boundary relation as (code prefix, code, name, centre).

    centre is the node id of its admin_centre member, None if the map
    names none. Returns None for anything but a region, district or
    community with an admin code.
    """
    t = rel.tags
    n, code = LEVELS.get(t.get("admin_level")), t.get("katotth")
    if t.get("boundary") != "administrative" or not code or not n:
        return None
    centre = next((x.ref for x in rel.members
                   if x.role == "admin_centre" and x.type == "n"), None)
    return code[:n], code, t.get("name:uk") or t.get("name"), centre


class Reader:
    """One pass over the map: collects a Map, plus what is needed only
    until the centres are resolved at the end.

    Nodes come before relations in the file, so settlements are known
    by the time a boundary names its centre; still, a centre may be a
    settlement without a code, kept aside until then.
    """

    def __init__(self):
        self.map = Map()
        self.seen = set()   # admin codes already taken
        self.coded = {}     # node id -> admin code, settlements kept
        self.codeless = {}  # node id -> node_place() without a code
        self.bounds = []    # (code prefix, boundary code, centre node)

    def node(self, o):
        """Take a settlement node: keep it, or count why it is not."""
        m = self.map
        place = node_place(o.tags, o.location)
        if place is None or place[4] is None:
            m.skipped["no_code"] += 1
            if place is not None:
                self.codeless[o.id] = place
        elif place[4] in self.seen:
            m.skipped["dup_code"] += 1
        else:
            self.seen.add(place[4])
            self.coded[o.id] = place[4]
            m.places.append(place)

    def relation(self, o):
        """Take an admin boundary: its name and where its centre is."""
        b = boundary(o)
        if b is not None:
            prefix, code, name, centre = b
            self.map.areas[prefix] = name
            if centre is not None:
                self.bounds.append((prefix, code, centre))

    def resolve_centres(self):
        """Fill map.centres; keep the code-less settlements that are
        centres.

        Deepest boundaries go first, so a code-less centre of both a
        district and its region (Simferopol) lands in the district. It
        takes that boundary's own code: the code starts with the area's
        prefix, which is all the tree needs, and no settlement has it.
        """
        m = self.map
        for prefix, code, node in sorted(self.bounds,
                                         key=lambda b: -len(b[0])):
            if node in self.codeless:
                name, type_, lat, lon, _, names = self.codeless.pop(node)
                m.places.append((name, type_, lat, lon, code, names))
                m.rescued.append(name)
                m.skipped["no_code"] -= 1
                self.coded[node] = code
            if node in self.coded:
                m.centres[prefix] = self.coded[node]


def read_pbf(path):
    """Read the OSM extract at path (.osm.pbf, or .opl in the tests)
    in one pass and return a Map: the admin areas, the cities and
    towns, and the areas' centres. Shows a spinner with a running
    count: the whole country takes a few seconds."""
    reader = Reader()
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
    places = reader.map.places
    with Progress(*cols, console=console) as progress:
        task = progress.add_task("read", n=0)
        for o in fp.with_filter(keys):
            if o.is_node() and o.tags.get("place") in PLACES:
                reader.node(o)
                if len(places) % 500 == 0:  # redraw now and then
                    progress.update(task, n=len(places))
            elif o.is_relation():
                reader.relation(o)
        reader.resolve_centres()
        progress.update(task, n=len(places))
    return reader.map
