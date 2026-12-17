"""Tests of finding settlements (search.py), distances (geo.py) and the
result tree (tree.py). The one test of Ukrainian sort order spells its
letters as escapes.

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
import pytest

from app import geo, search, tree
from tests.common import names_of, text_of


def test_haversine():
    """Kyiv - Lviv is about 469 km; the distance is symmetric."""
    kyiv, lviv = (50.4501, 30.5234), (49.8397, 24.0297)
    assert geo.haversine_km(*kyiv, *lviv) == pytest.approx(469, abs=2)
    assert geo.haversine_km(*lviv, *kyiv) == geo.haversine_km(*kyiv, *lviv)
    assert geo.haversine_km(*kyiv, *kyiv) == 0


def test_arrow():
    """A heading is drawn the way the threat flies: one from the north
    (heading south) points down, one from the east points left."""
    assert geo.arrow(180) == "↓"
    assert geo.arrow(270) == "←"
    assert geo.arrow(0) == geo.arrow(359) == "↑"
    assert geo.arrow(44) == "↗"


def test_search_substring_any_case(conn):
    """Part of a name in any case finds every settlement with it."""
    matches, _ = search.search(conn, "KOLAI")
    assert names_of(matches) == [("Mykolaivka", "town"),
                                 ("Mykolaivka", "village"),
                                 ("Mykolaivka", "village")]


def test_search_empty_query(conn):
    """An empty query finds nothing rather than everything."""
    assert search.search(conn, "  ")[0] == []


def test_search_alias(conn):
    """An old name finds the settlement and is reported as the alias.

    The village whose official name matches is not an alias match, even
    though its stored variant is spelt with a hyphen.
    """
    matches, _ = search.search(conn, "krasnyi lyman")
    alias = {m.name: m.alias for m in matches}
    assert alias == {"Lyman": "krasnyi lyman", "Krasnyi Lyman": None}


def test_search_filters(conn):
    """Filters are parts of region, district or community names."""
    def found(*filters):
        return names_of(search.search(conn, "mykol", filters)[0])

    assert found("beta") == [("Mykolaivka", "town")]
    assert found("alpha", "elm") == [("Mykolaivka", "village")]
    assert found("alpha", "beta") == []
    assert len(found("", " ")) == 3  # empty filters are ignored


def test_tree_minimal_qualification(conn):
    """Single-option levels merge into one line; the rest branch."""
    root = tree.build(*search.search(conn, "mykol"))
    assert root.count == 3
    text = text_of(tree.render(root, tree.FULL))
    # Alpha has only North here: one line. North splits by community.
    assert "Alpha region › North district" in text
    assert "Elm community" in text and "Oak community" in text
    assert "Beta region" in text
    assert "Mykolaivka town  48.00000 35.00000" in text


def test_fit_depth(conn):
    """The tree opens as deep as fits; deeper branches collapse."""
    root = tree.build(*search.search(conn, "mykol"))
    assert tree.fit_depth(root, None) == tree.FULL
    assert tree.fit_depth(root, 100) == tree.FULL
    assert tree.fit_depth(root, 3) == 1
    text = text_of(tree.render(root, 1))
    assert "North district (2)" in text
    assert "Oak community" not in text


def test_ukrainian_alphabet_order():
    """ghe-upturn, ie, i and yi sort where the Ukrainian alphabet has them.

    Letters, as escapes: ge, ghe-upturn, de; ye, ie, zhe; y, i, yi, short
    i. Plain code point order would put the second of each group last.
    """
    letters = ["г", "ґ", "д", "е", "є", "ж",
               "и", "і", "ї", "й"]
    assert sorted(reversed(letters), key=tree.abc) == letters
