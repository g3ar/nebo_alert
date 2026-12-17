"""Threat sources: one module and one class per source.

base.py holds what all sources share (class Source, Observation); each
other module reads one source. SOURCES lists the classes watch polls:
adding a source is a new module with a Source subclass, plus a line
here.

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
from app.sources.base import Observation, Source
from app.sources.mapa import Mapa
from app.sources.neptun import Neptun

SOURCES = [Neptun, Mapa]

__all__ = ["SOURCES", "Observation", "Source", "Neptun", "Mapa"]
