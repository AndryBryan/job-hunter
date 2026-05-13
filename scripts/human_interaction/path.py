"""Bezier path generation, Fitts' law timing, and sine speed profile.

All functions are pure — they compute trajectories without side effects.
"""

import math
import random
from collections.abc import Sequence

from scripts.human_interaction.constants import BezierConfig, FittsConfig


Point = tuple[float, float]
TimedPoint = tuple[float, float, float]


def _random_control_point(
	p0: Point,
	p3: Point,
	rng: random.Random,
	deviation_factor: float,
	t_fraction: float,
) -> Point:
	dx = p3[0] - p0[0]
	dy = p3[1] - p0[1]
	angle = math.atan2(dy, dx)
	perp = angle + math.pi / 2
	side = rng.choice([-1, 1])

	cx = p0[0] + dx * t_fraction + math.cos(perp) * deviation_factor * side
	cy = p0[1] + dy * t_fraction + math.sin(perp) * deviation_factor * side
	return (cx, cy)


def generate_bezier_path(
	p0: Point,
	p3: Point,
	steps: int | None = None,
	rng: random.Random | None = None,
) -> list[Point]:
	"""Build a cubic Bezier path between p0 and p3 with random control points.

	Returns a list of (x, y) tuples sampled along the curve.  The list
	includes p0 at index 0 and p3 at the last index.
	"""
	if rng is None:
		rng = random.Random()

	dist = math.hypot(p3[0] - p0[0], p3[1] - p0[1])

	if steps is None:
		steps = BezierConfig.STEPS_BASE + int(dist / 100 * BezierConfig.STEPS_PER_100PX)

	deviation = dist * rng.uniform(
		BezierConfig.DEVIATION_FACTOR_MIN, BezierConfig.DEVIATION_FACTOR_MAX
	)

	p1 = _random_control_point(p0, p3, rng, deviation, BezierConfig.CONTROL_POINT_ONE_T)
	p2 = _random_control_point(
		p0,
		p3,
		rng,
		deviation * BezierConfig.CONTROL_POINT_TWO_SCALE,
		BezierConfig.CONTROL_POINT_TWO_T,
	)

	points: list[Point] = []
	for i in range(steps + 1):
		t = i / steps
		mt = 1.0 - t
		x = mt**3 * p0[0] + 3 * mt**2 * t * p1[0] + 3 * mt * t**2 * p2[0] + t**3 * p3[0]
		y = mt**3 * p0[1] + 3 * mt**2 * t * p1[1] + 3 * mt * t**2 * p2[1] + t**3 * p3[1]
		points.append((x, y))

	return points


def sine_speed_profile(t: float) -> float:
	"""Speed factor at normalised path position t (0 → 1).

	Returns a value in (0, 1] peaking at t = 0.5 (slow → fast → slow).
	"""
	return (math.sin((t - 0.5) * math.pi) + 1.0) / 2.0


def apply_speed(
	points: Sequence[Point],
	total_duration_s: float,
) -> list[TimedPoint]:
	"""Assign per-waypoint delays following a sine speed profile.

	The sum of all delays equals *total_duration_s*.
	"""
	n = len(points)
	if n == 0:
		return []
	if n == 1:
		return [(points[0][0], points[0][1], total_duration_s)]

	raw_weights: list[float] = []
	for i in range(n):
		t = i / max(n - 1, 1)
		raw_weights.append(1.0 / (sine_speed_profile(t) + 0.12))

	total_weight = sum(raw_weights)
	scaled = [(w / total_weight) * total_duration_s for w in raw_weights]

	result: list[TimedPoint] = []
	for (x, y), delay in zip(points, scaled, strict=True):
		result.append((x, y, delay))
	return result


def apply_tremor(
	timed_points: list[TimedPoint],
	sigma: float,
	activate_at: float = 0.85,
	rng: random.Random | None = None,
) -> list[TimedPoint]:
	"""Add Gaussian micro-tremor noise to waypoints past *activate_at*.

	Delay is also increased proportionally in the tremor zone to simulate
	the hesitation of fine motor control.
	"""
	if rng is None:
		rng = random.Random()

	n = len(timed_points)
	if n < 3:
		return timed_points

	result: list[TimedPoint] = []
	for i, (x, y, delay) in enumerate(timed_points):
		t = i / max(n - 1, 1)
		if t >= activate_at:
			x += rng.gauss(0, sigma)
			y += rng.gauss(0, sigma)
			delay *= rng.uniform(1.3, 2.2)
		result.append((x, y, delay))

	return result


def fitts_duration(
	distance_px: float,
	target_size_px: int | None = None,
	rng: random.Random | None = None,
) -> float:
	"""Compute movement duration using Fitts' law.

	duration = a + b * log2(D / W + 1)

	Both a and b are randomised per call within the configured ranges.
	"""
	if rng is None:
		rng = random.Random()
	if target_size_px is None:
		target_size_px = FittsConfig.DEFAULT_TARGET_SIZE_PX

	a = rng.uniform(FittsConfig.A_MIN, FittsConfig.A_MAX)
	b = rng.uniform(FittsConfig.B_MIN, FittsConfig.B_MAX)
	duration = a + b * math.log2(distance_px / target_size_px + 1.0)
	return duration
