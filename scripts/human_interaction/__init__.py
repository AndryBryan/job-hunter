"""Human-like mouse interaction using Bézier paths and PyAutoGUI.

Public API
----------
human_click(x, y)
    Click at screen coordinate (x, y) with human-like movement.

This package replaces the old scripts/human_interaction.py.
Import path is identical::

    from scripts.human_interaction import human_click
"""

import random

from scripts.human_interaction.input_driver import PyAutoGuiBackend
from scripts.human_interaction.strategies import pick_strategy


_BACKEND = PyAutoGuiBackend()
_RNG = random.Random()


def human_click(x: int, y: int) -> None:
	"""Click at screen coordinate (x, y) with human-like mouse movement.

	Randomly selects one of several movement strategies each call so
	that no fixed fingerprintable pattern emerges over multiple clicks.
	"""
	_, strategy_fn = pick_strategy(_RNG)
	strategy_fn(_BACKEND, x, y, _RNG)
