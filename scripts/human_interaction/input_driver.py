"""Abstract input backend and PyAutoGUI implementation.

Swap backends here without touching any strategy code.
"""

from typing import Protocol

import pyautogui


class InputBackend(Protocol):
	"""Minimal mouse-control interface.

	Strategies call these methods; they never import pyautogui directly.
	"""

	def position(self) -> tuple[int, int]: ...
	def move_to(self, x: float, y: float) -> None: ...
	def click(self) -> None: ...


class PyAutoGuiBackend:
	"""Real-mouse backend via PyAutoGUI."""

	def position(self) -> tuple[int, int]:
		return pyautogui.position()  # pyright: ignore[reportAny]

	def move_to(self, x: float, y: float) -> None:
		pyautogui.moveTo(x, y, duration=0.0)  # pyright: ignore[reportAny]

	def click(self) -> None:
		pyautogui.click()  # pyright: ignore[reportAny]
