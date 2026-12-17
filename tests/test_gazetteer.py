"""Tests of building the gazetteer: names, the database (db.py) and
reading the OSM map (osm.py) from a tiny OPL file.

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
import shutil
from collections import Counter

import pytest

from app import db, gazetteer, osm, search
from tests.common import AREAS, PLACES

# A piece of the real map of Ukraine (tests/data/README.md says how it
# was cut): a region, one of its districts with its 8 communities and
# their settlements, the district of the region's centre, and Crimea
# with the Simferopol district, whose centre has no admin code.
SAMPLE = os.path.join(os.path.dirname(__file__), "data", "sample.osm.pbf")
MAP_URL = "https://example.org/ukraine-261216.osm.pbf"


def test_norm_name():
    """Case, apostrophes, hyphens and spaces do not matter."""
    assert db.norm_name("  Kam’yanka-Dniprovska ") == \
        "kam'yanka dniprovska"
    for apostrophe in "’ʼ‘`´'":
        assert db.norm_name(f"O{apostrophe}k") == "o'k"


def test_write_links_to_deepest_level(tmp_path):
    """Community if known, else district, else region; unknown skipped."""
    by_level = db.write(str(tmp_path / "x.db"), AREAS, PLACES, {})
    assert {n: len(v) for n, v in by_level.items()} == \
        {9: 3, 6: 1, 4: 1, None: 1}
    assert by_level[None] == [("Ghost", "UA9900000001")]


def test_area_tree(conn):
    """Districts hang on regions, communities on districts."""
    areas = search.load_areas(conn)
    by_name = dict(areas.values())  # name -> parent id
    assert by_name["Alpha region"] is None
    assert areas[by_name["North district"]][0] == "Alpha region"
    assert areas[by_name["Oak community"]][0] == "North district"


def test_area_centres(conn):
    """centre_id points at the centre settlement, NULL if unknown."""
    rows = dict(conn.execute(
        "SELECT a.name, s.name FROM areas a "
        "LEFT JOIN settlements s ON s.id = a.center_id"))
    assert rows["Alpha region"] == "Mykolaivka"
    assert rows["Oak community"] == "Krasnyi Lyman"
    assert rows["Elm community"] is None
    assert rows["Beta region"] is None


# A tiny map in OPL, the text form of OSM data that pyosmium reads like
# a .pbf. Node 1 has a code; node 2 has none but is the centre of a
# district and of its region, so it is kept and goes to the district;
# node 3 has no code and is nobody's centre, so it is skipped. Spaces
# in tag values are written as %20%; a backslash at the end of a line
# joins it with the next one, as OPL wants one object per line.
OPL = """\
n1 v1 x30.0 y50.0 Tplace=town,name=Oakton,katotth=UA0102001001
n2 v1 x31.0 y51.0 Tplace=city,name=Capital
n3 v1 x32.0 y52.0 Tplace=town,name=Nowhere
r1 v1 Mn2@admin_centre Tboundary=administrative,admin_level=4,\
katotth=UA01000000000000011,name=Alpha%20%region
r2 v1 Mn2@admin_centre Tboundary=administrative,admin_level=6,\
katotth=UA01020000000000022,name=North%20%district
r3 v1 Mn1@admin_centre Tboundary=administrative,admin_level=7,\
katotth=UA01020010000000033,name=Oak%20%community
"""


def test_read_pbf_centres(tmp_path):
    """Centres are found; a code-less centre is kept in the deepest
    area it is the centre of; other code-less settlements are skipped.
    """
    path = tmp_path / "tiny.opl"
    path.write_text(OPL)
    m = osm.read_pbf(str(path))
    assert m.areas == {"UA01": "Alpha region", "UA0102": "North district",
                       "UA0102001": "Oak community"}
    assert m.rescued == ["Capital"]
    assert m.skipped == {"no_code": 1, "dup_code": 0}
    assert m.centres == {"UA01": "UA01020000000000022",
                         "UA0102": "UA01020000000000022",
                         "UA0102001": "UA0102001001"}
    by_level = db.write(str(tmp_path / "x.db"), m.areas, m.places,
                        m.centres)
    assert by_level[6] == [("Capital", "UA01020000000000022")]


@pytest.fixture(name="build")
def fixture_build(monkeypatch, tmp_path):
    """gazetteer.build() in tmp_path, the sample served as the map."""
    def download(url, path, size):
        assert url == MAP_URL and size == os.path.getsize(SAMPLE)
        shutil.copy(SAMPLE, path)
    monkeypatch.setattr(gazetteer.net, "resolve",
                        lambda url: (MAP_URL, os.path.getsize(SAMPLE)))
    monkeypatch.setattr(gazetteer.net, "download", download)
    db_path = str(tmp_path / "nebo_alert.db")
    return lambda keep_map=False: gazetteer.build(db_path, keep_map) \
        or db.connect(db_path)


def test_build_from_sample(build, tmp_path, capsys):
    """The whole init on a real piece of map: every town of the district
    lands in its community, its villages are left out; the region's
    centre (in a district without communities here) and Simferopol (no
    admin code) are kept as centres; the map is deleted afterwards, an
    older partial one right away."""
    (tmp_path / "ukraine-261201.osm.pbf").write_bytes(b"partial")
    conn = build()
    # Regions have no parent, districts a region, communities a district.
    level = dict(conn.execute(
        "SELECT a.id, CASE WHEN a.parent_id IS NULL THEN 'region' "
        "WHEN p.parent_id IS NULL THEN 'district' ELSE 'community' END "
        "FROM areas a LEFT JOIN areas p ON p.id = a.parent_id"))
    assert Counter(level.values()) == \
        {"region": 2, "district": 3, "community": 8}
    where = Counter(level[a] for a, in conn.execute(
        "SELECT area_id FROM settlements"))
    assert where == {"community": 5, "district": 2}  # 2: the centres
    # Every region and district has its centre (a community whose
    # centre is a village has none); each region's centre is the centre
    # of one of its districts too (the region's centre and Simferopol).
    centre = dict(conn.execute("SELECT id, center_id FROM areas"))
    assert Counter(level[a] for a, c in centre.items() if c is None) \
        == {"community": 3}
    for region in (a for a, lv in level.items() if lv == "region"):
        assert centre[region] in {
            c for a, c in centre.items() if level[a] == "district"
            and conn.execute("SELECT parent_id FROM areas WHERE id = ?",
                             (a,)).fetchone()[0] == region}
    out = capsys.readouterr().out
    assert "settlements: 7" in out
    assert "kept without admin code, as area centres: 1" in out
    assert os.listdir(tmp_path) == ["nebo_alert.db"]


def test_build_keep_map(build, tmp_path):
    """--keep-map leaves the map for the next init."""
    build(keep_map=True)
    assert sorted(os.listdir(tmp_path)) == \
        ["nebo_alert.db", "ukraine-261216.osm.pbf"]
