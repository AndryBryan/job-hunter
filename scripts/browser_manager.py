"""Browser lifecycle management for job-hunter."""

from contextlib import asynccontextmanager
from pathlib import Path

import nodriver

from scripts.auth import check_logged_in, login_to_indeed
from scripts.browser_utils import cleanup_browser, ensure_page_cleared, human_sleep
from scripts.captcha_handler import _apply_stealth_patches
from scripts.config import CHECK_LOGIN, HEADLESS, Sleep
from scripts.logger import get_logger


logger = get_logger("browser_manager")


def get_browser_profile_dir() -> Path:
	"""Get the browser profile directory path."""
	return Path(__file__).parent.parent / ".browser_profile"


async def start_browser() -> nodriver.Browser:
	"""Start a browser instance with profile directory."""
	profile_dir = get_browser_profile_dir()
	profile_dir.mkdir(parents=True, exist_ok=True)
	return await nodriver.start(
		headless=HEADLESS,
		user_data_dir=str(profile_dir),
		browser_args=["--enable-features=IsolateOrigins,site-per-process"],
	)


@asynccontextmanager
async def browser_session(base_url: str):
	"""
	Context manager for browser lifecycle with stealth patches and login.

	Creates a page with stealth patches active before any Indeed navigation.
	Every page.get() call on the yielded page is patched.
	"""
	browser = await start_browser()
	try:
		page = await browser.get("about:blank")
		await _apply_stealth_patches(page)

		is_logged_in = False
		if CHECK_LOGIN:
			is_logged_in = await check_logged_in(page, base_url)
			if not is_logged_in:
				page = await login_to_indeed(browser, page)
		else:
			await page.get(base_url)
			await human_sleep(Sleep.SHORT)
			await ensure_page_cleared(page)

		yield browser, page, is_logged_in
	finally:
		await cleanup_browser(browser)
