"""The `nebo_alert` command line: init, locate, distance, watch,
heatmap.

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
import time

import requests
import typer
from rich import get_console

# watch is aliased: the command function below has the same name.
from app import db, gazetteer, geo, heat, picker, search, tree
from app import watch as watching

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
    """Matches for "name, filter, ..." and the area table."""
    name, *filters = query.split(",")
    return search.search(conn, name, filters)


def pick(conn, query):
    """Interactive choice (picker.pick); quitting exits with 1."""
    match = picker.pick(conn, query)
    if match is None:
        raise typer.Exit(1)
    return match


def resolve(conn, query):
    """Exactly one settlement for query.

    In a terminal the user searches and picks when the query does not
    name exactly one settlement; in a script (no terminal) asking is
    impossible, so print the candidates and exit with 1.
    """
    matches, areas = find(conn, query)
    if len(matches) == 1:
        return matches[0]
    if console.is_terminal:
        return pick(conn, query)
    if not matches:
        console.print(f"[red]not found:[/] {query}")
    else:
        console.print(f"[yellow]ambiguous:[/] {query} "
                      f"({len(matches)} matches)")
        console.print(tree.render(tree.build(matches, areas), tree.FULL))
    raise typer.Exit(1)


def show_one(conn, match):
    """Print a single settlement with its full path."""
    areas = search.load_areas(conn)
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
def locate(words: list[str] = typer.Argument(None, metavar="[NAME]",
                                             help=NAME_HELP)):
    """Show settlements as a tree: region > district > community.

    In a terminal a tree that does not fit the screen opens an
    interactive search (so does no NAME at all): type to narrow it,
    arrows to walk it, Enter to pick. Piped output is never collapsed.
    """
    conn = open_db()
    # Words are joined back, so a multi-word name needs no quotes.
    query = " ".join(words or [])
    if not console.is_terminal:
        if not query:
            console.print("[red]NAME is required without a terminal[/]")
            raise typer.Exit(1)
        matches, areas = find(conn, query)
        if not matches:
            console.print(f"[red]not found:[/] {query}")
            raise typer.Exit(1)
        console.print(tree.render(tree.build(matches, areas), tree.FULL))
        return
    matches, areas = find(conn, query) if query else ([], {})
    root = tree.build(matches, areas)
    if matches and tree.fit_depth(root, console.height - 1) == tree.FULL:
        console.print(tree.render(root, tree.FULL))
        return
    show_one(conn, pick(conn, query))


@app.command()
def distance(name1: str = typer.Argument(..., help=NAME_HELP),
             name2: str = typer.Argument(..., help=NAME_HELP)):
    """Straight-line distance between two settlements, km.

    In a terminal a name that matches none or several settlements
    opens an interactive search to pick one.
    """
    conn = open_db()
    a = resolve(conn, name1)
    b = resolve(conn, name2)
    show_one(conn, a)
    show_one(conn, b)
    km = geo.haversine_km(a.lat, a.lon, b.lat, b.lon)
    console.print(f"[bold]{km:.1f} km[/]")


@app.command()
def watch(words: list[str] = typer.Argument(None, metavar="[NAME]",
                                            help=NAME_HELP)):
    """Watch for threats reaching home, the settlement NAME.

    Home is picked as in locate: a name that matches none or
    several opens the interactive search (so does no NAME at all).
    Runs until Ctrl+C: polls the threat sources, stores the checked
    threats and shows the nearest ones, redrawn every few seconds;
    beeps when one is about to reach home.
    """
    conn = open_db()
    query = " ".join(words or [])
    if not query and not console.is_terminal:
        console.print("[red]NAME is required without a terminal[/]")
        raise typer.Exit(1)
    home = resolve(conn, query) if query else pick(conn, query)
    if not console.is_terminal:
        show_one(conn, home)  # a log says what is watched; a screen will
    conn.close()
    watching.run(db.DB_PATH, home)


@app.command()
def heatmap(
        minutes: float = typer.Option(heat.COLLECT_S / 60, "--minutes",
                                      help="How long to collect."),
        top: int = typer.Option(heat.TOP, "--top",
                                help="How many cities to show.")):
    """The cities with the most threats around them now.

    Polls the threat sources for a few minutes (storing them, as watch
    does), then ranks the cities by threats coming their way, then by
    threats around them, as watch would show them for each.
    """
    conn = open_db()
    stop, statuses = watching.start(db.DB_PATH)
    try:
        heat.collect(minutes * 60, statuses, console, conn, top)
    except KeyboardInterrupt:
        raise typer.Exit(130) from None
    stop.set()
    hot = heat.hottest(conn, int(time.time()), top)
    if not hot:
        console.print("quiet: no threats around any city")
        return
    console.print(heat.table(hot, search.Nearest(conn)))
