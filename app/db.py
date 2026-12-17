"""The SQLite database: where it lives, its schema, how it is written.

The database is built once by `nebo_alert init` and never updated in
place: to refresh it, delete the file and run init again (SPEC.md).
That is why there are no migrations or update dates here.

One database holds everything, in separate tables: the gazetteer
(areas, settlements, names), written once by init, and the live
data (threats and their observations), which watching adds and prunes
as it runs. Only checked and reconciled data gets there: a threat is
ours, not a source's (see tracker.py).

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
    parent_id INTEGER,      -- NULL = region; district -> region;
                            -- community -> district
    center_id INTEGER       -- settlement that is the area's centre;
                            -- NULL if the map names none
);
CREATE TABLE settlements (
    id        INTEGER PRIMARY KEY,
    name      TEXT NOT NULL,
    type      TEXT NOT NULL,    -- city, town
    area_id   INTEGER NOT NULL, -- deepest known level: community,
                                -- district or region
    lat       REAL NOT NULL,
    lon       REAL NOT NULL
);
CREATE TABLE names (
    name          TEXT NOT NULL,  -- normalized: official, old, variants
    settlement_id INTEGER NOT NULL
);
CREATE TABLE threats (
    id        INTEGER PRIMARY KEY,
    type      TEXT NOT NULL,     -- the most specific class reported:
                                 -- jet_drone, piston_drone, drone,
                                 -- cruise, ballistic, bomb, unknown
    last_seen INTEGER NOT NULL   -- unix time a source last reported
                                 -- it, a repeated spot included
);
CREATE TABLE observations (
    threat_id   INTEGER NOT NULL,  -- our threat (threats.id)
    source      TEXT NOT NULL,     -- who reported this observation
    source_id   TEXT NOT NULL,     -- the source's id of the threat
    observed_at INTEGER NOT NULL,  -- unix time the threat was there
    received_at INTEGER NOT NULL,  -- unix time we got it: data age
    lat         REAL NOT NULL,
    lon         REAL NOT NULL,
    heading     REAL               -- degrees; NULL if not given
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


# A threat and its observations are kept for a day after its last observation:
# enough to look back at an attack, small enough to need no index.
KEEP_S = 24 * 3600


def connect(path=DB_PATH):
    """Open the database (it must exist: see cli.open_db).

    Watching writes from one thread and reads from another, each with
    its own connection; the timeout lets the reader wait out a write
    instead of failing with "database is locked".
    """
    return sqlite3.connect(path, timeout=30)


def area_centres(db):
    """Normalized region name -> (lat, lon) of its centre.

    Sources name a region when they have no coordinates ("a missile at Odesa
    region"); such a signal is placed at the region's centre. Only
    regions: district and community names repeat across the country.
    """
    rows = db.execute(
        "SELECT a.name, s.lat, s.lon FROM areas a "
        "JOIN settlements s ON s.id = a.center_id "
        "WHERE a.parent_id IS NULL")
    return {norm_name(name): (lat, lon) for name, lat, lon in rows}


def new_threat(db, type_, last_seen):
    """Add one of our threats, of type_ (our class), first reported at
    last_seen; returns its id, which its observations will refer to.
    Only the tracker creates threats."""
    return db.execute("INSERT INTO threats(type, last_seen) VALUES(?, ?)",
                      (type_, last_seen)).lastrowid


def update_threat(db, threat_id, type_, last_seen):
    """Store what a new report changed about a threat: its type (a
    source may name it more precisely) and last_seen, the latest time
    any source reported it, repeats of a spot included."""
    db.execute("UPDATE threats SET type = ?, last_seen = ? WHERE id = ?",
               (type_, last_seen, threat_id))


def add_observation(db, threat_id, source, p, received_at):
    """Store observation p (a sources.Observation) of a threat. Repeats are the
    caller's to skip (tracker.Tracker knows what each source sent)."""
    db.execute(
        "INSERT INTO observations(threat_id, source, source_id, observed_at, "
        "received_at, lat, lon, heading) VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
        (threat_id, source, p.threat, p.observed_at, received_at, p.lat,
         p.lon, p.heading))


def recent_threats(db, since):
    """The threats some source has reported at or after since:
    {id: (type, last_seen)}. The screen and the heatmap show these;
    their positions come from threat_observations()."""
    rows = db.execute("SELECT id, type, last_seen FROM threats "
                      "WHERE last_seen >= ?", (since,))
    return {i: (t, last) for i, t, last in rows}


def threat_observations(db, since):
    """Observations made at or after since, for threats seen since then:
    {threat id: [(observed_at, lat, lon, heading, source, source_id)]},
    each list in time order."""
    out = {}
    for row in db.execute(
            "SELECT threat_id, observed_at, lat, lon, heading, source, "
            "source_id FROM observations WHERE observed_at >= ? "
            "ORDER BY observed_at", (since,)):
        out.setdefault(row[0], []).append(row[1:])
    return out


def prune(db, now):
    """Delete the threats last seen more than KEEP_S ago, with all
    their observations; returns the number of threats deleted."""
    cutoff = now - KEEP_S
    db.execute("DELETE FROM observations WHERE threat_id IN ("
               "SELECT id FROM threats WHERE last_seen < ?)", (cutoff,))
    cur = db.execute("DELETE FROM threats WHERE last_seen < ?", (cutoff,))
    db.commit()
    return cur.rowcount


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


def insert_settlements(db, area_id, places):
    """Insert settlements and their names under their deepest area.

    Returns (by_level, row_of): by_level as write() returns it, row_of
    maps an admin code to the settlement's row id.
    """
    by_level = {9: [], 6: [], 4: [], None: []}
    row_of = {}  # admin code -> settlement row id, to link the centres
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
        row_of[code] = cur.lastrowid
        db.executemany(
            "INSERT INTO names(name, settlement_id) VALUES(?, ?)",
            [(v, cur.lastrowid) for v in {norm_name(x) for x in names}])
    return by_level, row_of


def write(db_path, areas, places, centres):
    """Write a new database from osm.read_pbf() output.

    centres maps an area's code prefix to its centre's admin code.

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

    by_level, row_of = insert_settlements(db, area_id, places)
    db.executemany("UPDATE areas SET center_id = ? WHERE id = ?",
                   [(row_of[code], area_id[key])
                    for key, code in centres.items()
                    if key in area_id and code in row_of])
    db.commit()
    db.close()
    os.replace(tmp, db_path)  # atomic on the same filesystem
    return by_level
