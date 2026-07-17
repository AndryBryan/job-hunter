import asyncio
import random
from collections.abc import Callable
from typing import Any

from scripts.captcha_handler import (
	auto_solve_turnstile,
	detect_cloudflare_challenge,
	wait_for_captcha_resolution,
)
from scripts.config import (
	AUTO_CAPTCHA,
	BROWSER_MAX_RETRIES,
	BROWSER_RETRY_TIMEOUT,
	CAPTCHA_TIMEOUT,
	Sleep,
)
from scripts.logger import get_logger


logger = get_logger("browser_utils")


async def human_sleep(config: tuple[float, float]) -> None:
	min_sec, max_sec = config
	duration = random.uniform(min_sec, max_sec)
	await asyncio.sleep(duration)


async def wait_for_with_retry(
	page, selector: str, timeout: int = BROWSER_RETRY_TIMEOUT
) -> Any | None:
	await human_sleep(Sleep.SHORT)

	for attempt in range(BROWSER_MAX_RETRIES):
		try:
			element = await page.wait_for(selector, timeout=timeout)
			return element
		except TimeoutError:
			if attempt < BROWSER_MAX_RETRIES - 1:
				logger.warning(
					"Attempt %d/%d failed for '%s' — timed out after %ds",
					attempt + 1,
					BROWSER_MAX_RETRIES,
					selector,
					timeout,
				)
		except Exception:
			if attempt < BROWSER_MAX_RETRIES - 1:
				logger.warning(
					"Attempt %d/%d failed for '%s' — CDP protocol error (DOM in flux, retrying)",
					attempt + 1,
					BROWSER_MAX_RETRIES,
					selector,
				)

		if attempt < BROWSER_MAX_RETRIES - 1:
			await asyncio.sleep(Sleep.POLL)

	logger.warning(
		"Selector '%s' not found after %d attempts", selector, BROWSER_MAX_RETRIES
	)
	return None


async def wait_for_condition(
	condition_fn: Callable[[], bool], timeout: int = 10
) -> None:
	loop = asyncio.get_running_loop()
	start = loop.time()
	while not condition_fn():
		if loop.time() - start > timeout:
			raise TimeoutError("Condition not met")
		await asyncio.sleep(Sleep.POLL)
	await human_sleep(Sleep.SHORT)


async def find_button_by_text(page, text: str) -> Any | None:
	all_buttons = await page.find_all("button")
	for btn in all_buttons:
		btn_text = btn.text.strip() if btn.text else ""
		if text in btn_text:
			return btn
	return None


async def cleanup_browser(browser) -> None:
	"""Gracefully close all browser tabs and stop the browser."""
	logger.info("Cleaning up browser...")
	for tab in list(browser.tabs):
		try:
			await tab.close()
		except Exception as e:
			logger.debug("Failed to close tab: %s", e)
	try:
		browser.stop()
	except Exception as e:
		logger.debug("Failed to stop browser: %e", e)


async def ensure_page_cleared(page, timeout: int = CAPTCHA_TIMEOUT) -> bool:
	"""
	Ensure page is free of Cloudflare challenges.

	Attempts automatic CDP solving first, then falls back to waiting for
	manual resolution.
	"""
	if await detect_cloudflare_challenge(page):
		if AUTO_CAPTCHA:
			logger.debug("Cloudflare challenge detected, attempting auto-solve...")
			if await auto_solve_turnstile(page):
				return True
			logger.debug("Auto-solve failed, waiting for manual resolution")
		else:
			logger.debug("Auto-captcha disabled, waiting for manual resolution")
		await wait_for_captcha_resolution(page, timeout)
		return True
	return False
