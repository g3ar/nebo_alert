"""Tests of net.py: retries, JSON requests, resumed downloads. The
network is replaced by a fake server; no real pauses.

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
import requests

from app import net


def test_retries_double_up_to_128(monkeypatch):
    """Without progress the pauses go 1, 2 ... 128 s, then it gives up."""
    waits = []
    monkeypatch.setattr(net.time, "sleep", waits.append)

    def fail():
        raise requests.ConnectionError("down")

    with pytest.raises(requests.ConnectionError):
        net.with_retries("test", fail)
    assert waits == [1, 2, 4, 8, 16, 32, 64, 128]


def test_retries_restart_after_progress(monkeypatch):
    """A failed attempt that moved forward restarts the pauses at 1 s."""
    waits, done = [], [0]
    monkeypatch.setattr(net.time, "sleep", waits.append)

    def flaky():
        done[0] += 1
        if done[0] < 5:
            # Some bytes arrived before the break only on attempt 3.
            if done[0] == 3:
                done.append("bytes")
            raise requests.ConnectionError("broken")
        return "ok"

    assert net.with_retries("test", flaky, progress=lambda: len(done)) \
        == "ok"
    assert waits == [1, 2, 1, 2]


class FakeResponse:
    """Just enough of a requests response for net.py."""

    def __init__(self, status, body=b"", length=None, data=None):
        self.status_code, self.body, self.data = status, body, data
        self.headers = {"Content-Length": str(
            len(body) if length is None else length)}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        """A 4xx or 5xx status is an error, as in requests."""
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def iter_content(self, size):
        """The body in pieces of size bytes."""
        for i in range(0, len(self.body), size):
            yield self.body[i:i + size]

    def json(self):
        """The decoded body."""
        return self.data


def fake_server(monkeypatch, *responses):
    """requests.get answering with responses in turn; returns the list
    of the headers each request was sent with. No real pauses."""
    asked, answers = [], iter(responses)

    def get(url, headers, **_):
        assert url.startswith("https://")
        asked.append(headers)
        return next(answers)
    monkeypatch.setattr(net.requests, "get", get)
    monkeypatch.setattr(net.time, "sleep", lambda s: None)
    return asked


def test_get_json_retries(monkeypatch):
    """A server error is retried; then the JSON comes back."""
    fake_server(monkeypatch, FakeResponse(503),
                FakeResponse(200, data={"ok": 1}))
    assert net.get_json("https://example.org/api") == {"ok": 1}


def test_download_resumes(monkeypatch, tmp_path):
    """A stream that ends early without an error is resumed with a
    Range request for the bytes still missing."""
    path = str(tmp_path / "map")
    asked = fake_server(monkeypatch,
                        FakeResponse(200, b"0123", length=10),
                        FakeResponse(206, b"456789"))
    net.download("https://example.org/map", path, 10)
    with open(path, "rb") as f:
        assert f.read() == b"0123456789"
    assert "Range" not in asked[0] and asked[1]["Range"] == "bytes=4-"


def test_download_server_ignores_range(monkeypatch, tmp_path):
    """A server answering a Range request with the whole file (200):
    the partial file is started over, not glued to it."""
    path = tmp_path / "map"
    path.write_bytes(b"01xx")
    fake_server(monkeypatch, FakeResponse(200, b"0123456789"))
    net.download("https://example.org/map", str(path), 10)
    assert path.read_bytes() == b"0123456789"


def test_download_nothing_left(monkeypatch, tmp_path):
    """A complete file is not asked for at all; with the size unknown,
    "nothing left" (416) leaves the file as it is."""
    path = tmp_path / "map"
    path.write_bytes(b"0123456789")
    asked = fake_server(monkeypatch, FakeResponse(416))
    net.download("https://example.org/map", str(path), 10)
    assert not asked
    net.download("https://example.org/map", str(path), 0)
    assert len(asked) == 1 and path.read_bytes() == b"0123456789"
