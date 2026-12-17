"""Tests of the interactive picker (picker.py), driven with simulated keys.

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
import asyncio

from app import picker


def drive(conn, text, *keys):
    """Run the picker headless, press keys; returns what it exited with."""
    async def go():
        app = picker.Picker(conn, text)
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.press(*keys)
            await pilot.pause()
        return app.return_value
    return asyncio.run(go())


def test_picker_type_and_enter(conn):
    """Typing narrows the search; Enter takes the only match."""
    match = drive(conn, "mykol", ",", "b", "e", "t", "a", "enter")
    assert (match.name, match.type) == ("Mykolaivka", "town")


def test_picker_walk_tree(conn):
    """Arrows walk the tree; Enter on a settlement picks it.

    Lines: Ukraine, Alpha region > North district, Elm community,
    Mykolaivka (in Elm) ...
    """
    match = drive(conn, "mykol", "down", "down", "down", "enter")
    assert (match.lat, match.lon) == (50.1, 30.1)


def test_picker_escape(conn):
    """Esc quits without a choice."""
    assert drive(conn, "mykol", "escape") is None
