"""Browser lifecycle management for job-hunter."""

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import nodriver

from scripts.browser_utils import cleanup_browser, ensure_page_cleared, human_sleep
from scripts.config import HEADLESS, Sleep
from scripts.logger import get_logger


logger = get_logger("browser_manager")


def get_browser_profile_dir() -> Path:
	"""Get the browser profile directory path."""
	return Path(__file__).parent.parent / ".browser_profile"


async def start_browser() -> nodriver.Browser:
	"""Start a browser instance with profile directory."""
	profile_dir = get_browser_profile_dir()
	profile_dir.mkdir(parents=True, exist_ok=True)
	return await nodriver.start(headless=HEADLESS, user_data_dir=str(profile_dir))


async def ensure_logged_in(browser: nodriver.Browser, base_url: str) -> Any:
	"""Ensure user is logged in, performing login if needed.

	Args:
		browser: The nodriver browser instance.
		base_url: The base URL of Indeed.

	Returns:
		A logged-in page instance.
	"""
	from scripts.auth import check_logged_in, login_to_indeed

	if await check_logged_in(browser, base_url):
		logger.info("Already logged in, using existing session")
		return await browser.get(base_url)

	logger.info("Not logged in, performing login")
	return await login_to_indeed(browser)


@asynccontextmanager
async def browser_session(base_url: str):
	"""Context manager for browser lifecycle with login.

	Yields:
		Tuple of (browser, page) where page is logged in.

	Usage:
		async with browser_session(base_url) as (browser, page):
			await page.get(url)
	"""
	browser = await start_browser()
	try:
		page = await ensure_logged_in(browser, base_url)
		yield browser, page
	finally:
		await cleanup_browser(browser)


async def new_page(browser: nodriver.Browser, url: str) -> Any:
	"""Navigate to a URL and handle captcha if present.

	Args:
		browser: The nodriver browser instance.
		url: The URL to navigate to.

	Returns:
		The page after navigation.
	"""
	page = await browser.get(url)
	await human_sleep(Sleep.SHORT)

	await ensure_page_cleared(page)

	return page
