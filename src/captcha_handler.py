import asyncio
import logging
import time
from typing import Any


logger = logging.getLogger("captcha_handler")

CLOUDFLARE_SELECTORS = [
	"#cf-challenge-root",
	".challenge-running",
	"#cf-challenge-container",
	".cf-challenge-container",
	"iframe[src*='cloudflare']",
	"iframe[src*='turnstile']",
	"input[name='cf-turnstile-response']",
	"div[data-sitekey]",
	"div[class*='cloudflare']",
	"div[class*='cf-']",
]

CLOUDFLARE_TEXTS = [
	"verify you are human",
	"checking your browser",
	"cloudflare",
	"just a moment",
	"confirmation",
	"security check",
]


async def detect_cloudflare_challenge(page: Any) -> bool:
	for selector in CLOUDFLARE_SELECTORS:
		try:
			element = await page.select(selector)
			if element:
				logger.debug("Captcha detected via selector: %s", selector)
				return True
		except Exception:
			continue

	try:
		page_text = await page.evaluate("document.body.innerText.toLowerCase()")
		if page_text:
			page_text_lower = page_text.lower()
			for text_indicator in CLOUDFLARE_TEXTS:
				if text_indicator in page_text_lower:
					logger.debug("Captcha detected via text: %s", text_indicator)
					return True
	except Exception as e:
		logger.debug("Error checking page text: %s", e)

	try:
		title = await page.evaluate("document.title.toLowerCase()")
		if title:
			for text_indicator in CLOUDFLARE_TEXTS:
				if text_indicator in title.lower():
					logger.debug("Captcha detected via title: %s", text_indicator)
					return True
	except Exception as e:
		logger.debug("Error checking title: %s", e)

	return False


async def wait_for_captcha_resolution(
	page: Any, timeout: int, check_interval: int = 1
) -> bool:
	logger.warning("Captcha detected! Waiting for manual resolution...")

	start_time = time.time()
	elapsed = 0

	while elapsed < timeout:
		if not await detect_cloudflare_challenge(page):
			logger.info("Captcha resolved successfully")
			return True

		remaining = timeout - elapsed
		logger.warning(
			"Captcha still present... %ds elapsed, %ds remaining", elapsed, remaining
		)

		await asyncio.sleep(check_interval)
		elapsed = int(time.time() - start_time)

	raise TimeoutError(f"Captcha not resolved after {timeout} seconds")
