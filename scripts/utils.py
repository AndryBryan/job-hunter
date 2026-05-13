"""Generic utility functions for job-hunter."""

import asyncio
import random
from collections.abc import Callable
from typing import Any

from scripts.config import RETRY_BASE_DELAY, RETRY_MAX_ATTEMPTS, RETRY_MAX_DELAY


def get_retry_delay(attempt: int) -> float:
	"""Calculate exponential backoff delay for retry attempts."""
	delay = min(RETRY_BASE_DELAY * (2**attempt), RETRY_MAX_DELAY)
	jitter = random.uniform(0.5, 1.5)
	return delay * jitter


def deduplicate_list(items: list[str]) -> list[str]:
	"""Remove duplicates from a list while preserving order."""
	seen: set[str] = set()
	deduped: list[str] = []
	for item in items:
		if item not in seen:
			seen.add(item)
			deduped.append(item)
	return deduped


async def retry_async(
	operation: Callable[..., Any],
	*args: Any,
	max_attempts: int = RETRY_MAX_ATTEMPTS,
	on_failure: Callable[[int, Exception], None] | None = None,
	**kwargs: Any,
) -> Any:
	"""Retry an async operation with exponential backoff.

	Args:
		operation: Async callable to execute and retry.
		max_attempts: Number of retry attempts.
		on_failure: Optional callback(attempt, exception) for logging.
		*args, **kwargs: Arguments passed to operation.

	Returns:
		Operation result if successful.

	Raises:
		Last exception if all attempts fail.
	"""
	last_error: Exception | None = None
	for attempt in range(max_attempts):
		try:
			return await operation(*args, **kwargs)
		except Exception as e:
			last_error = e
			if on_failure:
				on_failure(attempt, e)
			if attempt < max_attempts - 1:
				delay = get_retry_delay(attempt)
				await asyncio.sleep(delay)
	raise last_error if last_error else RuntimeError("All retries failed")
