"""Finding settlements by part of a name.

Search is a plain substring match over every stored name variant: a
three-letter query finds every settlement with those letters anywhere
in any of its names. A full scan of ~33 k short strings takes
milliseconds, so there is no index and no fancy matching to maintain.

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
    settlement (region, district or community), so a common village
    name plus the first letters of a region and a district leaves only
    the villages of that district (examples in SPEC.md, "CLI").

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
