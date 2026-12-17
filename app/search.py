"""Finding settlements: by part of a name, or nearest to a point.

Search is a plain substring match over every stored name variant: a
three-letter query finds every settlement with those letters anywhere
in any of its names. A full scan of ~1.6 k short strings (cities and
towns, with their old names) takes milliseconds, so there is no index
and no fancy matching to maintain.

Nearest names where a threat is now ("12 km NE of Широке"). It runs
for every threat on every redraw of the watch screen, so it keeps the
settlements in memory on a coarse grid and looks only at the cells
around the point.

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
from collections import namedtuple

from app import geo
from app.db import norm_name

# One found settlement. alias is the old/alternative name that matched,
# or None when the official name itself matched.
Match = namedtuple("Match", "id name type lat lon area_id alias")

# instr() compares bytes; both sides are already normalized in Python
# (db.norm_name), so Cyrillic case is not an issue here.
SEARCH = """
SELECT s.id, s.name, s.type, s.lat, s.lon, s.area_id, n.name
FROM names n JOIN settlements s ON s.id = n.settlement_id
WHERE instr(n.name, ?) > 0
"""


def load_areas(db):
    """All areas as id -> (name, parent_id): ~1.6 k rows, cheap."""
    return {i: (n, p) for i, n, p in
            db.execute("SELECT id, name, parent_id FROM areas")}


def path(areas, aid):
    """Area ids from the region down to aid (following parent_id up)."""
    out = []
    while aid is not None:
        out.append(aid)
        aid = areas[aid][1]
    return out[::-1]


def search(db, query, filters=()):
    """Settlements whose name contains query.

    Each filter must occur in the name of some area above the
    settlement (region, district or community), so a common town
    name plus the first letters of a region and a district leaves only
    the towns of that district (examples in SPEC.md, "CLI").

    Returns (matches, areas): a list of Match and the area table from
    load_areas(), which the caller needs to draw the tree.
    """
    areas = load_areas(db)
    q = norm_name(query)
    if not q:
        return [], areas
    found = {}
    for sid, name, type_, lat, lon, aid, matched in db.execute(SEARCH,
                                                                (q,)):
        if q in norm_name(name):
            matched = None  # the official name matches: no alias
        # A settlement can match by several names; keep the official
        # match if there is one, so it is not shown as an alias.
        if sid not in found or found[sid].alias:
            found[sid] = Match(sid, name, type_, lat, lon, aid, matched)
    filters = [norm_name(f) for f in filters if f.strip()]
    if not filters:
        return list(found.values()), areas
    # Each area name is normalized once, not once per match: a short
    # query matches thousands of settlements, and the interactive
    # search (picker.py) runs this on every keystroke.
    normed = {aid: norm_name(n) for aid, (n, _) in areas.items()}

    def passes(match):
        names = [normed[a] for a in path(areas, match.area_id)]
        return all(any(f in n for n in names) for f in filters)

    return [m for m in found.values() if passes(m)], areas


class Nearest:
    """Answers "which settlement is nearest to this point?" fast enough
    to ask it for every threat on every redraw.

    All settlements are kept in memory, sorted into grid cells of
    CELL_DEG; a lookup reads only the cells around the point, ring by
    ring outwards, instead of the whole country. It also knows the
    areas, to say where a settlement is (label).
    """
    CELL_DEG = 0.2   # grid cell: ~22 km north-south, ~14 km east-west
    MAX_RING = 10    # look up to ~2 degrees away (launch areas abroad)

    def __init__(self, db):
        self.areas = load_areas(db)
        self.grid = {}
        for row in db.execute(
                "SELECT id, name, type, lat, lon, area_id "
                "FROM settlements"):
            m = Match(*row, None)
            self.grid.setdefault(self.cell(m.lat, m.lon), []).append(m)

    def cell(self, lat, lon):
        """The grid cell of a point."""
        return int(lat // self.CELL_DEG), int(lon // self.CELL_DEG)

    def ring(self, centre, r):
        """Settlements in the cells exactly r cells from centre."""
        ci, cj = centre
        for i in range(ci - r, ci + r + 1):
            for j in range(cj - r, cj + r + 1):
                if max(abs(i - ci), abs(j - cj)) == r:
                    yield from self.grid.get((i, j), ())

    def find(self, lat, lon):
        """(Match, km) of the nearest settlement, or None if there is
        none within MAX_RING cells.

        The first ring with any settlement may still miss a nearer one
        just across the next ring's border, so one more ring is read.
        """
        centre, found = self.cell(lat, lon), []
        for r in range(self.MAX_RING + 1):
            found.extend(self.ring(centre, r))
            if found:
                found.extend(self.ring(centre, r + 1))
                break
        if not found:
            return None
        return min(((m, geo.haversine_km(lat, lon, m.lat, m.lon))
                    for m in found), key=lambda x: x[1])

    def label(self, match, region=True):
        """The settlement with where it is: "Снігурівка, Баштанський
        район, Миколаївська область"; with region False, the district
        alone ("Снігурівка, Баштанський район"). Without a district the
        region stands in for it; an area named as the settlement
        itself is not repeated, so Kyiv and Sevastopol are their bare
        names."""
        chain = path(self.areas, match.area_id)[:2]
        names = [self.areas[a][0] for a in reversed(chain)]
        if not region:
            names = names[:1]
        return ", ".join([match.name] +
                         [n for n in names if n != match.name])
