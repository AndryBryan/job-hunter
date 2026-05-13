"""Mouse movement strategies with distinct ending patterns.

Each strategy produces a different observable ending sequence so no
single invariant fingerprint emerges across clicks.
"""

import math
import random
import time
from collections.abc import Callable

from scripts.human_interaction.constants import (
	OvershootConfig,
	PostClickConfig,
	StageOffsetConfig,
	StrategyConfig,
	TremorConfig,
)
from scripts.human_interaction.input_driver import InputBackend
from scripts.human_interaction.path import (
	Point,
	apply_speed,
	apply_tremor,
	fitts_duration,
	generate_bezier_path,
)


def _execute_bezier_segment(
	backend: InputBackend,
	from_pos: Point,
	to_pos: Point,
	tremor_sigma: float | None = None,
	tremor_from: float = 0.85,
	rng: random.Random | None = None,
) -> None:
	"""Move from *from_pos* to *to_pos* along a Bézier path.

	If *tremor_sigma* is given, Gaussian micro-tremor is applied to
	waypoints past *tremor_from* fraction of the path.
	"""
	if rng is None:
		rng = random.Random()

	dist = math.hypot(to_pos[0] - from_pos[0], to_pos[1] - from_pos[1])
	duration = fitts_duration(dist, rng=rng)

	points = generate_bezier_path(from_pos, to_pos, rng=rng)
	timed = apply_speed(points, duration)

	if tremor_sigma is not None:
		timed = apply_tremor(
			timed, sigma=tremor_sigma, activate_at=tremor_from, rng=rng
		)

	for x, y, delay in timed:
		backend.move_to(x, y)
		time.sleep(delay)


def _tremor_sigma(dist: float) -> float:
	return TremorConfig.SIGMA_BASE + (dist / 100.0) * TremorConfig.SIGMA_PER_100PX


def _radial_offset(
	cx: float, cy: float, d_min: float, d_max: float, rng: random.Random
) -> Point:
	angle = rng.uniform(0, 2 * math.pi)
	dist = rng.uniform(d_min, d_max)
	return (cx + dist * math.cos(angle), cy + dist * math.sin(angle))


def _overshoot_target(start: Point, target: Point, rng: random.Random) -> Point:
	angle = math.atan2(target[1] - start[1], target[0] - start[0])
	angle += rng.uniform(-OvershootConfig.ANGLE_NOISE, OvershootConfig.ANGLE_NOISE)
	dist = rng.uniform(OvershootConfig.DISTANCE_MIN, OvershootConfig.DISTANCE_MAX)
	return (
		target[0] + dist * math.cos(angle),
		target[1] + dist * math.sin(angle),
	)


def _should_overshoot(rng: random.Random) -> bool:
	return rng.random() < OvershootConfig.PROBABILITY


def _short_sleep(rng: random.Random) -> None:
	time.sleep(rng.uniform(0.04, 0.12))


def _micro_sleep(rng: random.Random) -> None:
	time.sleep(rng.uniform(0.02, 0.06))


# ─── Strategies ─────────────────────────────────────────────────────────────
# Each has a deliberately different ending pattern so no invariant emerges.


def click_direct(backend: InputBackend, x: int, y: int, rng: random.Random) -> None:
	"""Single Bézier approach → pause → click."""
	sx, sy = backend.position()
	if (sx, sy) == (x, y):
		_micro_sleep(rng)
		backend.click()
		time.sleep(
			rng.uniform(
				PostClickConfig.SLEEP_AFTER_CLICK_MIN,
				PostClickConfig.SLEEP_AFTER_CLICK_MAX,
			)
		)
		return

	dist = math.hypot(x - sx, y - sy)
	_execute_bezier_segment(
		backend, (sx, sy), (x, y), tremor_sigma=_tremor_sigma(dist), rng=rng
	)
	_micro_sleep(rng)
	backend.click()
	time.sleep(
		rng.uniform(
			PostClickConfig.SLEEP_AFTER_CLICK_MIN, PostClickConfig.SLEEP_AFTER_CLICK_MAX
		)
	)


def click_two_stage(backend: InputBackend, x: int, y: int, rng: random.Random) -> None:
	"""Offset → sleep → Bézier-with-tremor → click (no post-move pause)."""
	sx, sy = backend.position()
	if (sx, sy) == (x, y):
		_micro_sleep(rng)
		backend.click()
		time.sleep(
			rng.uniform(
				PostClickConfig.SLEEP_AFTER_CLICK_MIN,
				PostClickConfig.SLEEP_AFTER_CLICK_MAX,
			)
		)
		return

	mid = _radial_offset(
		x,
		y,
		StageOffsetConfig.TWO_STAGE_DIST_MIN,
		StageOffsetConfig.TWO_STAGE_DIST_MAX,
		rng,
	)
	_execute_bezier_segment(backend, (sx, sy), mid, rng=rng)
	_short_sleep(rng)

	dist = math.hypot(x - mid[0], y - mid[1])
	_execute_bezier_segment(
		backend, mid, (x, y), tremor_sigma=_tremor_sigma(dist), tremor_from=0.0, rng=rng
	)
	backend.click()
	time.sleep(
		rng.uniform(
			PostClickConfig.SLEEP_AFTER_CLICK_MIN, PostClickConfig.SLEEP_AFTER_CLICK_MAX
		)
	)


def click_three_stage(
	backend: InputBackend, x: int, y: int, rng: random.Random
) -> None:
	"""Offset → sleep → overshoot → sleep → Bézier → pause → click."""
	sx, sy = backend.position()
	if (sx, sy) == (x, y):
		_micro_sleep(rng)
		backend.click()
		time.sleep(
			rng.uniform(
				PostClickConfig.SLEEP_AFTER_CLICK_MIN,
				PostClickConfig.SLEEP_AFTER_CLICK_MAX,
			)
		)
		return

	mid = _radial_offset(
		x,
		y,
		StageOffsetConfig.THREE_STAGE_DIST_MIN,
		StageOffsetConfig.THREE_STAGE_DIST_MAX,
		rng,
	)
	_execute_bezier_segment(backend, (sx, sy), mid, rng=rng)
	_short_sleep(rng)

	over = _overshoot_target(mid, (x, y), rng)
	_execute_bezier_segment(backend, mid, over, rng=rng)
	_short_sleep(rng)

	dist = math.hypot(x - over[0], y - over[1])
	_execute_bezier_segment(
		backend, over, (x, y), tremor_sigma=_tremor_sigma(dist), rng=rng
	)
	_micro_sleep(rng)
	backend.click()
	time.sleep(
		rng.uniform(
			PostClickConfig.SLEEP_AFTER_CLICK_MIN, PostClickConfig.SLEEP_AFTER_CLICK_MAX
		)
	)


def click_overshoot(backend: InputBackend, x: int, y: int, rng: random.Random) -> None:
	"""Overshoot → correction-with-tremor → immediate click (no pause)."""
	sx, sy = backend.position()
	if (sx, sy) == (x, y):
		_micro_sleep(rng)
		backend.click()
		time.sleep(
			rng.uniform(
				PostClickConfig.SLEEP_AFTER_CLICK_MIN,
				PostClickConfig.SLEEP_AFTER_CLICK_MAX,
			)
		)
		return

	over = _overshoot_target((sx, sy), (x, y), rng)
	dist_to_over = math.hypot(over[0] - sx, over[1] - sy)
	_execute_bezier_segment(
		backend, (sx, sy), over, tremor_sigma=_tremor_sigma(dist_to_over), rng=rng
	)
	_micro_sleep(rng)

	correction_dist = math.hypot(x - over[0], y - over[1])
	_execute_bezier_segment(
		backend, over, (x, y), tremor_sigma=_tremor_sigma(correction_dist), rng=rng
	)
	backend.click()
	time.sleep(
		rng.uniform(
			PostClickConfig.SLEEP_AFTER_CLICK_MIN, PostClickConfig.SLEEP_AFTER_CLICK_MAX
		)
	)


def click_tremor(backend: InputBackend, x: int, y: int, rng: random.Random) -> None:
	"""Constant heavy tremor throughout → immediate click at arrival."""
	sx, sy = backend.position()
	if (sx, sy) == (x, y):
		_micro_sleep(rng)
		backend.click()
		time.sleep(
			rng.uniform(
				PostClickConfig.SLEEP_AFTER_CLICK_MIN,
				PostClickConfig.SLEEP_AFTER_CLICK_MAX,
			)
		)
		return

	dist = math.hypot(x - sx, y - sy)
	_execute_bezier_segment(
		backend,
		(sx, sy),
		(x, y),
		tremor_sigma=_tremor_sigma(dist) * 1.5,
		tremor_from=0.20,
		rng=rng,
	)
	backend.click()
	time.sleep(
		rng.uniform(
			PostClickConfig.SLEEP_AFTER_CLICK_MIN, PostClickConfig.SLEEP_AFTER_CLICK_MAX
		)
	)


# ─── Registry ───────────────────────────────────────────────────────────────

StrategyFn = Callable[[InputBackend, int, int, random.Random], None]

STRATEGIES: dict[str, StrategyFn] = {
	"direct": click_direct,
	"two_stage": click_two_stage,
	"three_stage": click_three_stage,
	"overshoot": click_overshoot,
	"tremor_click": click_tremor,
}


def pick_strategy(
	rng: random.Random,
) -> tuple[str, StrategyFn]:
	"""Weighted-random strategy selection."""
	names = list(StrategyConfig.WEIGHTS.keys())
	weights = list(StrategyConfig.WEIGHTS.values())
	name = rng.choices(names, weights=weights)[0]
	return name, STRATEGIES[name]
