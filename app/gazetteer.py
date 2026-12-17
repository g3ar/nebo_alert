"""Building the gazetteer: what `nebo_alert init` does, step by step.

1. Ask Geofabrik which dated map file is the latest (net.resolve).
2. Download it next to the database, resuming a partial file
   (net.download).
3. Read settlements, admin areas and their centres from it in one
   pass (osm.read_pbf).
4. Write the database (db.write).
5. Delete the map (unless --keep-map) and print a short report.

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
import glob
import os
import time

from rich import get_console

from app import db, net, osm

# The whole country in one file (~850 MB). Public Overpass servers were
# tried first and proved too busy and unreliable for a country-sized
# query; Geofabrik serves ready-made daily extracts.
PBF_URL = "https://download.geofabrik.de/europe/ukraine-latest.osm.pbf"
LIST_MAX = 10  # the report names the exceptions when there are this few

console = get_console()


def remove_old_maps(here, current):
    """Delete partial downloads of older map versions next to current.

    Files are named like ukraine-261215.osm.pbf; a new day means a new
    name, and an old partial file can't be resumed into the new one.
    """
    prefix = os.path.basename(current).split("-", maxsplit=1)[0]
    for old in glob.glob(os.path.join(here, prefix + "-*.osm.pbf")):
        if old != current:
            os.remove(old)


def names_if_few(names):
    """Comma-separated names if there are at most LIST_MAX of them."""
    names = sorted(set(names))
    return ", ".join(names) if len(names) <= LIST_MAX else ""


def report_centres(areas, centres):
    """Print how many areas of each level have a centre, naming the few
    that don't: a sudden gap means the map changed, not the code.
    """
    parts, missing = [], []
    for n, label in ((4, "regions"), (6, "districts"),
                     (9, "communities")):
        keys = [k for k in areas if len(k) == n]
        have = sum(1 for k in keys if k in centres)
        parts.append(f"{have}/{len(keys)} {label}")
        missing += [areas[k] for k in keys if k not in centres]
    console.print(f"  centres: {', '.join(parts)}  "
                  f"{names_if_few(missing)}".rstrip())


def report(areas, by_level, skipped):
    """Print what was built, by level, naming the few exceptions.

    Settlements not linked to a community are exceptions, not a second
    kind of normal; naming them right away shows whether they are the
    expected ones (Crimea, Kyiv, Sevastopol, the exclusion zone) or a
    sign that something in the map changed.
    """
    def count(n):
        return sum(1 for k in areas if len(k) == n)

    console.print(f"  areas: {count(4)} regions, {count(6)} districts, "
                  f"{count(9)} communities")
    total = sum(len(by_level[n]) for n in (9, 6, 4))
    console.print(f"  settlements: {total}")
    regions_of = (areas.get(code[:4], code[:4]) for _, code in by_level[6])
    rows = [
        ("in a community", by_level[9], ""),
        ("district only, no community", by_level[6],
         names_if_few(regions_of)),
        ("region only, no district", by_level[4],
         names_if_few(name for name, _ in by_level[4])),
    ]
    width = max(len(label) for label, _, _ in rows) + 1
    for label, items, note in rows:
        if items:
            line = f"    {label + ':':<{width}} {len(items):>6}  {note}"
            console.print(line.rstrip())
    out = [f"{skipped['no_code']} without name or admin code",
           f"{skipped['dup_code']} duplicate admin codes"]
    if by_level[None]:
        out.append(f"{len(by_level[None])} with unknown admin code")
    console.print("  skipped: " + ", ".join(out))


def build(db_path, keep_map=False):
    """Download the map, build the database at db_path, report.

    keep_map leaves the map on disk, so the next init (after deleting
    the database) skips the 15-minute download: handy while debugging
    the parser. Network errors that outlive the retries propagate as
    requests.RequestException; the partial map stays for the next run.
    """
    t0 = time.time()
    url, size = net.resolve(PBF_URL)
    here = os.path.dirname(db_path)
    pbf = os.path.join(here, url.rsplit("/", 1)[1])
    remove_old_maps(here, pbf)
    net.download(url, pbf, size)
    try:
        m = osm.read_pbf(pbf)
        by_level = db.write(db_path, m.areas, m.places, m.centres)
    finally:
        if keep_map:
            console.print(f"  map kept: {pbf}")
        else:
            os.remove(pbf)
    report(m.areas, by_level, m.skipped)
    report_centres(m.areas, m.centres)
    if m.rescued:
        console.print(f"  kept without admin code, as area centres: "
                      f"{len(m.rescued)}  {names_if_few(m.rescued)}"
                      .rstrip())
    console.print(f"[green]done in {time.time() - t0:.0f}s[/]: {db_path}")
