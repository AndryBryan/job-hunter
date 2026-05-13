"""Gaussian micro-tremor and endpoint jitter models.

Provides continuous tremor for waypoint streams and discrete endpoint
jitter for strategies that need a final correction step.
"""

import random

from scripts.human_interaction.constants import TremorConfig


def gaussian_endpoint_jitter(
	x: int,
	y: int,
	distance: float,
	sigma_base: float | None = None,
	sigma_per_100px: float | None = None,
	rng: random.Random | None = None,
) -> tuple[int, int]:
	"""Sample a jittered endpoint offset whose sigma scales with distance.

	Larger movements produce more endpoint variance, matching human
	aiming error (Fitts' law corollary).
	"""
	if rng is None:
		rng = random.Random()
	if sigma_base is None:
		sigma_base = TremorConfig.SIGMA_BASE
	if sigma_per_100px is None:
		sigma_per_100px = TremorConfig.SIGMA_PER_100PX

	sigma = sigma_base + (distance / 100.0) * sigma_per_100px
	jx = x + round(rng.gauss(0, sigma))
	jy = y + round(rng.gauss(0, sigma))
	return (jx, jy)
