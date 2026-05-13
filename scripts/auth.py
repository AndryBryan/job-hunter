from typing import Any

from scripts.browser_utils import (
	ensure_page_cleared,
	find_button_by_text,
	human_sleep,
	wait_for_condition,
	wait_for_with_retry,
)
from scripts.config import LOGIN_EMAIL, LOGIN_PASSWORD, LOGIN_URL, AuthSelector, Sleep
from scripts.logger import get_logger


logger = get_logger("auth")


async def check_logged_in(browser, base_url: str) -> bool:
	"""Check if the user is already logged into Indeed.

	Args:
		browser: The nodriver browser instance.
		base_url: The base URL of Indeed (e.g., 'https://br.indeed.com').

	Returns:
		True if logged in, False otherwise.
	"""
	logger.info("Checking login status...")
	logger.debug("Navigating to %s", base_url)
	page = await browser.get(base_url)
	logger.debug("Navigation complete, waiting for page stabilization...")
	await human_sleep(Sleep.MEDIUM)

	logger.debug("Checking for Cloudflare challenges...")
	await ensure_page_cleared(page)

	logger.debug("Evaluating login state script...")
	is_logged_in: bool = await page.rate(
		"window.mosaic?.initialData?.isLoggedIn ?? false"
	)
	logger.info("Login status: %s", is_logged_in)
	return is_logged_in


async def login_to_indeed(browser) -> Any:
	logger.info("Attempting to log in to Indeed via Google...")

	login_url = LOGIN_URL
	page = await browser.get(login_url)
	await human_sleep(Sleep.SHORT)

	await ensure_page_cleared(page)

	logger.info("Looking for Continue with Google button...")
	google_btn = await find_button_by_text(page, "Continue with Google")

	if not google_btn:
		raise RuntimeError("Continue with Google button not found")

	await google_btn.click()
	await wait_for_condition(lambda: len(browser.tabs) >= 2)

	if len(browser.tabs) < 2:
		raise RuntimeError("Google login tab not opened")

	google_tab = browser.tabs[1]
	logger.info("Switching to Google tab")

	logger.info("Looking for Google email input...")
	email_input = await wait_for_with_retry(google_tab, AuthSelector.GOOGLE_EMAIL_INPUT)
	if email_input is None:
		raise RuntimeError("Google email input not found")

	login_email = LOGIN_EMAIL
	login_password = LOGIN_PASSWORD

	await email_input.send_keys(login_email)
	logger.info("Google email entered")

	logger.info("Clicking Next...")
	next_btn = await find_button_by_text(google_tab, "Next")
	if not next_btn:
		raise RuntimeError("Next button not found")

	await next_btn.click()
	password_input = await wait_for_with_retry(
		google_tab, AuthSelector.GOOGLE_PASSWORD_INPUT
	)

	logger.info("Looking for Google password input...")
	if password_input is None:
		password_input = await wait_for_with_retry(
			google_tab, AuthSelector.GOOGLE_PASSWORD_INPUT
		)
		if password_input is None:
			raise RuntimeError("Google password input not found")

	await password_input.send_keys(login_password)
	logger.info("Google password entered")

	logger.info("Clicking Next to submit...")
	next_btn = await find_button_by_text(google_tab, "Next")
	if not next_btn:
		raise RuntimeError("Submit button not found")

	await next_btn.click()

	logger.info("Waiting for redirect to Indeed...")
	indeed_tab = browser.tabs[0]
	await wait_for_condition(lambda: "/auth" not in indeed_tab.url.lower())

	logger.info("Closing Google tab...")
	if len(browser.tabs) > 1:
		await google_tab.close()

	if "indeed.com" not in indeed_tab.url.lower():
		raise RuntimeError(
			f"Login verification failed: Redirected away from Indeed to '{indeed_tab.url}'"
		)
	logger.info("Login successful!")
	return indeed_tab
