"""Tests of motion.py: speed and heading from the observations, the course and
the time left until a threat reaches home.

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

from app import motion
from tests.common import T0


def test_motion_regression():
    """Observations flying east at ~450 km/h towards home, west of it."""
    rows = [(T0 + i * 60, 50.0, 29.0 + i * 0.0975, None)
            for i in range(5)]  # 0.0975 deg of longitude ~ 7 km here
    m = motion.motion(50.0, 30.0, rows)
    assert m.speed == pytest.approx(419, abs=5)
    assert m.heading == pytest.approx(90, abs=1)
    assert m.course == "to you"
    assert m.enter == pytest.approx(33.6 / 419 * 3600, rel=0.03)
    assert m.distance == pytest.approx(43.6, abs=1)


def test_motion_single_observation_and_still():
    """One observation: the source's heading decides; a scatter around
    one place has neither speed nor heading, and after HOLD_S it is
    "holding"."""
    m = motion.motion(50.0, 30.0, [(T0, 50.0, 29.0, 270.0)])
    assert m.speed is None and m.course == "away"
    rows = [(T0, 50.0, 29.0, None), (T0 + 600, 50.0, 29.001, None)]
    m = motion.motion(50.0, 30.0, rows)
    assert m.speed is None and m.heading is None
    assert m.course == "holding"
    rows = [(T0, 50.0, 29.0, None), (T0 + 60, 50.0, 29.001, None)]
    assert motion.motion(50.0, 30.0, rows).course is None  # too short


def test_course():
    """A threat closing in: to you when its line passes within
    REACH_KM, near within COMING_KM, passing beyond; past its closest
    point it flies away."""
    assert motion.course(0, 50, 180) == "to you"
    assert motion.course(0, 50, 190) == "to you"   # passes ~8.7 km off
    assert motion.course(0, 50, 200) == "near"     # ~17 km off
    assert motion.course(0, 150, 220) == "near"    # ~96 km off
    assert motion.course(0, 150, 230) == "passing"  # ~115 km off
    assert motion.course(0, 50, 100) == "near"     # ~49 km off
    assert motion.course(0, 50, 80) == "away"      # past the closest
    assert motion.course(0, 50, 10) == "away"
    assert motion.course(0, 5, 0) == "away"  # overhead, flying out
    assert motion.course(0, 50, None) is None
    m = motion.Motion(0, 150, None, 220, "near", None, None)
    assert m.miss == pytest.approx(96.4, abs=0.5)
    assert motion.Motion(0, 1, None, None, None, None, None).miss is None


def test_reach():
    """Where along its heading a threat enters and leaves a circle."""
    assert motion.reach(0, 50, 180) == pytest.approx((40, 60))
    assert motion.reach(0, 150, 180, 100) == pytest.approx((50, 250))
    assert motion.reach(0, 5, 0) == pytest.approx((0, 5))
    assert motion.reach(0, 50, 0) is None   # flying away
    assert motion.reach(0, 50, 90) is None  # misses


def test_arrival():
    """A drone 50 km north flying S, heading only: typical speed; the
    time left shrinks with the age of the news (however old: the row's
    life bounds it) and ends when it's past."""
    m = motion.motion(50.0, 30.0, [(T0, 50.4497, 30.0, 180.0)], "drone")
    assert m.speed is None and m.course == "to you"
    assert m.enter == pytest.approx(40 / 185 * 3600, rel=0.01)  # ~13 min
    assert m.closest == pytest.approx(50 / 185 * 3600, rel=0.01)
    assert motion.arrival(m, 60) == pytest.approx(m.enter - 60)
    assert motion.arrival(m, 600) == pytest.approx(m.enter - 600)  # old
    m = motion.motion(50.0, 30.0, [(T0, 50.4497, 30.0, 180.0)], "unknown")
    assert m.course == "to you" and m.enter is None  # no speed to guess
    # A cruise missile 12 km north flying S: in the circle in 9 s, out
    # of it 99 s after its observation.
    near = motion.Motion(0, 12, 800, 180, "to you", 9, 99, 54)
    assert motion.arrival(near, 60) == 0           # there already
    assert motion.arrival(near, 100) is None       # gone past by now
    assert motion.course_now(near, 53) == "to you"
    assert motion.course_now(near, 54) == "passed"  # by the closest
    # Seen 5 km off: there, whatever its line.
    over = motion.Motion(0, 5, 800, 180, "away", None, None)
    assert motion.arrival(over, 60) == motion.arrival(over, 300) == 0
    assert motion.course_now(m, 10 ** 6) == "to you"  # no speed: no time


def test_motion_short_span_and_scatter():
    """The piston Shahed two sources placed ~9 km apart within 54 s:
    no speed measured from that, the latest heading a source gave
    instead, at the typical speed. Over 3 min, a speed impossible for
    the type is the scatter too."""
    rows = [(T0, 50.1728, 36.2627, 211.0),
            (T0 + 35, 50.2104, 36.1538, None),
            (T0 + 54, 50.244, 36.2841, 248.1)]
    m = motion.motion(50.0, 36.0, rows, "piston_drone")
    assert m.speed is None and m.heading == 248.1
    # 14 km a minute east, over 4 min: 840 km/h.
    rows = [(T0 + i * 60, 50.0, 29.0 + i * 0.195, 90.0 if i == 0 else None)
            for i in range(5)]
    m = motion.motion(50.0, 30.0, rows, "piston_drone")
    assert m.speed is None and m.heading == 90.0
    assert motion.motion(50.0, 30.0, rows, "cruise").speed == \
        pytest.approx(838, abs=10)


def test_motion_too_slow():
    """A source kept a Shahed on one spot for 7 min, then moved it 7 km:
    43 km/h is no flight, the source's heading at the typical speed."""
    rows = [(T0 - 574, 47.8579, 35.1946, 242.6),
            (T0 - 436, 47.8579, 35.1946, 242.6),
            (T0 - 169, 47.8579, 35.1946, 242.6),
            (T0, 47.8292, 35.1119, None)]
    m = motion.motion(48.0, 34.0, rows, "drone")
    assert m.speed is None and m.heading == 242.6
