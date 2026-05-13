"""Centralized tunable constants for human-like mouse interaction.

All values are configurable in one place. Backed by scripts.config where
appropriate; otherwise using hardcoded research-calibrated defaults.
"""

from typing import ClassVar


class BezierConfig:
	"""Parameters for cubic Bezier path generation.

	Reference: ghost-cursor, OxyMouse, and 2024-2026 scraping-wiki research.
	"""

	STEPS_BASE: int = 40
	STEPS_PER_100PX: int = 15
	DEVIATION_FACTOR_MIN: float = 0.15
	DEVIATION_FACTOR_MAX: float = 0.40
	CONTROL_POINT_TWO_SCALE: float = 0.3
	CONTROL_POINT_ONE_T: float = 0.25
	CONTROL_POINT_TWO_T: float = 0.75


class FittsConfig:
	"""Fitts' law timing parameters:  duration = a + b * log2(D / W + 1).

	D = distance to target (px), W = target width (px).
	a = intercept (minimum movement time), b = slope (speed).
	Both vary per-move within the ranges below.
	"""

	A_MIN: float = 0.06
	A_MAX: float = 0.12
	B_MIN: float = 0.20
	B_MAX: float = 0.35
	DEFAULT_TARGET_SIZE_PX: int = 20


class TremorConfig:
	"""Micro-tremor applied during the final approach phase.

	Simulates natural hand muscle instability when aiming at a target.
	"""

	SIGMA_BASE: float = 0.5
	SIGMA_PER_100PX: float = 0.25
	ACTIVATE_AT_FRACTION: float = 0.85
	TREMOR_DELAY_MULTIPLIER_MIN: float = 1.3
	TREMOR_DELAY_MULTIPLIER_MAX: float = 2.2


class OvershootConfig:
	"""Overshoot behaviour — occurs ~30 % of the time on final approach."""

	PROBABILITY: float = 0.30
	DISTANCE_MIN: float = 15.0
	DISTANCE_MAX: float = 35.0
	ANGLE_NOISE: float = 0.3


class StageOffsetConfig:
	"""Radial offset parameters for multi-stage strategies."""

	TWO_STAGE_DIST_MIN: float = 20.0
	TWO_STAGE_DIST_MAX: float = 50.0
	THREE_STAGE_DIST_MIN: float = 40.0
	THREE_STAGE_DIST_MAX: float = 70.0


class StrategyConfig:
	"""Strategy selection weights.

	Each strategy has a distinct ending pattern so no invariant
	fingerprint emerges.
	"""

	WEIGHTS: ClassVar[dict[str, float]] = {
		"direct": 0.20,
		"two_stage": 0.25,
		"three_stage": 0.20,
		"overshoot": 0.20,
		"tremor_click": 0.15,
	}


class PostClickConfig:
	"""Delay ranges around the click event itself (seconds)."""

	SLEEP_BEFORE_CLICK_MIN: float = 0.02
	SLEEP_BEFORE_CLICK_MAX: float = 0.08
	SLEEP_AFTER_CLICK_MIN: float = 0.05
	SLEEP_AFTER_CLICK_MAX: float = 0.15
