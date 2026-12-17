"""The SQLite database: where it lives, its schema, how it is written.

The database is built once by `nebo_alert init` and never updated in
place: to refresh it, delete the file and run init again (SPEC.md).
That is why there are no migrations or update dates here.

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
import os
import sqlite3

# The database lives in the project directory, one level above app/.
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(HERE, "nebo_alert.db")

SCHEMA = """
CREATE TABLE areas (
    id        INTEGER PRIMARY KEY,
    name      TEXT NOT NULL,
    parent_id INTEGER       -- NULL = region; district -> region;
                            -- community -> district
);
CREATE TABLE settlements (
    id        INTEGER PRIMARY KEY,
    name      TEXT NOT NULL,
    type      TEXT NOT NULL,    -- city, town, village, hamlet
    area_id   INTEGER NOT NULL, -- deepest known level: community,
                                -- district or region
    lat       REAL NOT NULL,
    lon       REAL NOT NULL
);
CREATE TABLE names (
    name          TEXT NOT NULL,  -- normalized: official, old, variants
    settlement_id INTEGER NOT NULL
);
"""

# The same apostrophe is typed in five different ways across OSM and
# official posts (U+2019, U+02BC, U+2018, backtick, acute). One form
# makes all spellings of a name equal.
APOSTROPHES = str.maketrans({c: "'" for c in "\u2019\u02bc\u2018`\u00b4"})


def norm_name(s):
    """The form names are stored and searched in.

    Lower case, one apostrophe character, hyphens as spaces, single
    spaces: a hyphenated name and its lower-case spaced spelling
    become equal.
    Python's lower() handles Cyrillic; SQLite's lower() does not, which
    is why normalization happens here and not in SQL.
    """
    return " ".join(s.translate(APOSTROPHES).lower().replace("-", " ")
                    .split())


def connect(path=DB_PATH):
    """Open the database (it must exist: see cli.open_db)."""
    return sqlite3.connect(path)


def insert_areas(db, areas):
    """Insert the area tree; returns admin code prefix -> row id.

    Shorter prefixes are parents of longer ones (UA12 > UA1202 >
    UA1202001), so sorting by length inserts every parent before its
    children. A community whose district is unknown hangs on the region.
    """
    area_id = {}
    for key in sorted(areas, key=len):
        parent = next((area_id[k] for k in (key[:6], key[:4])
                       if len(k) < len(key) and k in area_id), None)
        cur = db.execute("INSERT INTO areas(name, parent_id) VALUES(?, ?)",
                         (areas[key], parent))
        area_id[key] = cur.lastrowid
    return area_id


def write(db_path, areas, places):
    """Write a new database from osm.read_pbf() output.

    The file is built under a temporary name and renamed at the end: a
    crash or Ctrl+C halfway leaves no half-built database that the next
    run would mistake for a complete one.

    Returns {prefix length or None: [(name, code)]}: settlements grouped
    by the deepest level found for them (9 community, 6 district,
    4 region, None for an unknown code - those are not written).
    """
    tmp = db_path + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)  # left over from an interrupted run
    db = sqlite3.connect(tmp)
    db.executescript(SCHEMA)
    area_id = insert_areas(db, areas)

    by_level = {9: [], 6: [], 4: [], None: []}
    for name, type_, lat, lon, code, names in places:
        # Attach to the deepest level that exists in the map: most
        # settlements get a community; Crimea has no communities mapped,
        # Kyiv and Sevastopol have no district.
        n = next((n for n in (9, 6, 4) if code[:n] in area_id), None)
        by_level[n].append((name, code))
        if n is None:
            continue
        cur = db.execute(
            "INSERT INTO settlements(name, type, area_id, lat, lon) "
            "VALUES(?, ?, ?, ?, ?)",
            (name, type_, area_id[code[:n]], lat, lon))
        db.executemany(
            "INSERT INTO names(name, settlement_id) VALUES(?, ?)",
            [(v, cur.lastrowid) for v in {norm_name(x) for x in names}])

    db.commit()
    db.close()
    os.replace(tmp, db_path)  # atomic on the same filesystem
    return by_level
