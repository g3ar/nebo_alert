"""The `nebo_alert` command line: init, locate, distance.

Only argument handling and output live here; the work is done by the
other modules. Typer turns the functions below into subcommands, their
arguments into command-line arguments and their docstrings into
`--help` text.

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

import requests
import typer
from rich import get_console

from app import db, gazetteer, geo, search, tree

app = typer.Typer(no_args_is_help=True, add_completion=False,
                  help="Early warning for fast air threats near one "
                       "location.")
console = get_console()

NAME_HELP = ("Part of a settlement name, any case. Narrow it with parts "
             "of region, district or community names after commas: "
             '"name, filter, ...".')


def open_db():
    """Connect to the database, or tell the user how to build it."""
    if not os.path.exists(db.DB_PATH):
        console.print("[red]database not found[/], run: nebo_alert init")
        raise typer.Exit(1)
    return db.connect()


def find(conn, query):
    """Matches for "name, filter, ..."; exits with 1 if none."""
    name, *filters = query.split(",")
    matches, areas = search.search(conn, name, filters)
    if not matches:
        console.print(f"[red]not found:[/] {query}")
        raise typer.Exit(1)
    return matches, areas


def pick(root):
    """Interactive choice (tree.browse); quitting exits with 1."""
    match = tree.browse(root)
    if match is None:
        raise typer.Exit(1)
    return match


def resolve(conn, query):
    """Exactly one settlement for query.

    In a terminal the user picks among several matches; in a script
    (no terminal) asking is impossible, so print the candidates and
    exit with 1.
    """
    matches, areas = find(conn, query)
    if len(matches) == 1:
        return matches[0], areas
    root = tree.build(matches, areas)
    if console.is_terminal:
        console.print(f"[yellow]{query}: {len(matches)} matches, "
                      "pick one[/]")
        return pick(root), areas
    console.print(f"[yellow]ambiguous:[/] {query} ({len(matches)} matches)")
    console.print(tree.render(root, tree.FULL))
    raise typer.Exit(1)


def show_one(match, areas):
    """Print a single settlement with its full path."""
    console.print(tree.render(tree.build([match], areas), tree.FULL))


@app.command()
def init(keep_map: bool = typer.Option(
        False, "--keep-map",
        help="Keep the downloaded map; the next init reuses it.")):
    """Build the settlements database if it is missing.

    Downloads the ~850 MB OSM map of Ukraine; takes minutes.
    """
    if os.path.exists(db.DB_PATH):
        console.print(f"database exists: {db.DB_PATH}\n"
                      "to rebuild: delete it and run init again")
        return
    try:
        gazetteer.build(db.DB_PATH, keep_map)
    except requests.RequestException as exc:
        # The retries in net.py already waited up to 128 s; the partial
        # map stays on disk and the next init resumes it.
        console.print(f"[red]download failed:[/] {exc}\n"
                      "run init again later, it resumes from where it "
                      "stopped")
        raise typer.Exit(1) from exc


@app.command()
def locate(words: list[str] = typer.Argument(..., metavar="NAME",
                                             help=NAME_HELP)):
    """Show settlements as a tree: region > district > community.

    In a terminal, branches that do not fit the screen are collapsed
    and you walk down by number. Piped output is never collapsed.
    """
    # Words are joined back, so a multi-word name needs no quotes.
    matches, areas = find(open_db(), " ".join(words))
    root = tree.build(matches, areas)
    limit = console.height - 1 if console.is_terminal else None
    depth = tree.fit_depth(root, limit)
    if depth == tree.FULL:
        console.print(tree.render(root, depth))
        return
    show_one(pick(root), areas)


@app.command()
def distance(name1: str = typer.Argument(..., help=NAME_HELP),
             name2: str = typer.Argument(..., help=NAME_HELP)):
    """Straight-line distance between two settlements, km."""
    conn = open_db()
    a, areas = resolve(conn, name1)
    b, _ = resolve(conn, name2)
    show_one(a, areas)
    show_one(b, areas)
    km = geo.haversine_km(a.lat, a.lon, b.lat, b.lon)
    console.print(f"[bold]{km:.1f} km[/]")
