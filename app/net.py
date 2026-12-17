"""Network calls that survive a bad connection.

The tool runs on home links during power cuts (4G, overloaded towers),
so every network call follows one rule (SPEC.md, "Non-functional
requirements"): on an error wait 1, 2, 4 ... 128 s and try again; give
up only if even the 128 s pause brought no progress; any progress
resets the pause to 1 s. Short pauses keep a flaky link usable, the
doubling keeps us from hammering a server that is down, and the limit
makes a dead link fail in about four minutes instead of hanging.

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
from rich import get_console
from rich.progress import (BarColumn, DownloadColumn, Progress, TextColumn,
                           TimeRemainingColumn, TransferSpeedColumn)

from app import __version__

# Public servers (OSM ones in particular) ask clients to identify
# themselves; some refuse requests without a User-Agent.
UA = {"User-Agent": f"nebo_alert/{__version__} (personal script)"}
MAX_WAIT = 128  # the longest pause between retries, s
CHUNK = 1 << 20  # download in 1 MB pieces: progress moves, memory stays low

console = get_console()  # Rich's shared console: one output for all modules


def file_size(path):
    """Size of path in bytes, 0 if it does not exist."""
    return os.path.getsize(path) if os.path.exists(path) else 0


def with_retries(what, fn, progress=lambda: 0):
    """Call fn(); on network errors retry with pauses 1, 2, 4 ... 128 s.

    what     -- short description for the "retry in N s" messages
    progress -- returns how far the job got (e.g. bytes on disk); if a
                failed attempt still moved it forward, the link works,
                just badly, so the pauses start again from 1 s
    """
    wait = 1
    while True:
        before = progress()
        try:
            return fn()
        except requests.RequestException as exc:
            if progress() > before:
                wait = 1
            if wait > MAX_WAIT:
                raise  # 128 s and still nothing: the link is dead
            console.print(f"  [yellow]{what}: {type(exc).__name__}, "
                          f"retry in {wait}s[/]")
            time.sleep(wait)
            wait *= 2


def get_json(url):
    """GET url and decode its JSON, with retries.

    A bad status or a body that isn't JSON counts as a network error
    too (requests' JSONDecodeError is a RequestException): a server
    that is restarting often answers with an HTML error page.
    """
    def get():
        r = requests.get(url, headers=UA, timeout=30)
        r.raise_for_status()
        return r.json()
    return with_retries(url.split("/")[2], get)


def resolve(url):
    """Follow redirects of url; returns (final url, size in bytes).

    Used to pin a "latest" link to the dated file behind it, so that a
    download resumed later never glues together two different versions.
    A spinner shows that we are waiting for the server, not stuck.
    """
    def head():
        r = requests.head(url, headers=UA, allow_redirects=True, timeout=30)
        r.raise_for_status()
        return r.url, int(r.headers.get("Content-Length", 0))

    host = url.split("/")[2]
    with console.status(f"asking {host} for the latest file"):
        return with_retries(f"asking {host}", head)


def download(url, path, size):
    """Download url to path with a progress bar, resuming a partial file.

    size is the full size from resolve(). A file of exactly that size is
    taken as already downloaded: Geofabrik answers a request for bytes
    past the end with the whole file (HTTP 200) instead of "nothing
    left" (HTTP 416), so we must not ask at all.
    """
    if size and file_size(path) == size:
        console.print(f"  already downloaded: {path}")
        return
    cols = (TextColumn("downloading map"), BarColumn(), DownloadColumn(),
            TransferSpeedColumn(), TimeRemainingColumn())
    with Progress(*cols, console=console) as progress:
        task = progress.add_task("download", total=None)

        def attempt():
            # Ask only for the bytes we don't have yet (HTTP Range).
            have = file_size(path)
            headers = dict(UA, Range=f"bytes={have}-") if have else UA
            with requests.get(url, headers=headers, stream=True,
                              timeout=(30, 60)) as r:
                if r.status_code == 416:  # nothing left to fetch
                    return
                r.raise_for_status()
                if r.status_code == 200:  # server ignored Range: restart
                    have = 0
                total = have + int(r.headers.get("Content-Length", 0))
                progress.update(task, total=total, completed=have)
                with open(path, "ab" if have else "wb") as f:
                    for chunk in r.iter_content(CHUNK):
                        f.write(chunk)
                        progress.advance(task, len(chunk))
            # A dropped connection can end the stream quietly, without
            # an exception; treat a short file as an error to retry.
            if file_size(path) < total:
                raise requests.ConnectionError(
                    "connection closed before the end")

        # Progress = bytes on disk: a drop after some bytes resets the
        # pauses, so a slow but alive link never runs out of retries.
        with_retries("download", attempt, progress=lambda: file_size(path))
