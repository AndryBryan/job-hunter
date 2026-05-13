import asyncio
import random
import time

from scripts.config import CAPTCHA_TIMEOUT_SECONDS, Sleep
from scripts.human_interaction import human_click
from scripts.logger import get_logger


logger = get_logger("captcha_handler")

CLOUDFLARE_JS_CHECK = """
(() => {
    if (document.querySelector("iframe[src*='cloudflare'], iframe[src*='turnstile'], input[name='cf-turnstile-response']")) return true;
    const text = document.body?.innerText?.toLowerCase() || "";
    return /verify you are human|checking your browser|cloudflare|just a moment/.test(text);
})()
"""


async def detect_cloudflare_challenge(page) -> bool:
	try:
		result = await page.rate(CLOUDFLARE_JS_CHECK)
		if result:
			logger.debug("Captcha detected")
		else:
			logger.debug("No captcha detected")
		return bool(result)
	except Exception as e:
		logger.debug("Error detecting captcha: %s", e)
		return False


async def auto_solve_turnstile_with_pyautogui(page) -> bool:
	"""Attempt to auto-solve a Cloudflare Turnstile checkbox using PyAutoGUI.

	Locates the Turnstile iframe in the page DOM, translates its position to
	screen coordinates, and performs a human-like click on the checkbox region.
	Makes exactly one attempt. The caller should fall back to manual resolution
	if this returns False.
	"""
	logger.info("Attempting auto-solve with PyAutoGUI...")
	try:
		start = time.time()
		rects = None

		while time.time() - start < CAPTCHA_TIMEOUT_SECONDS:
			rects = await page.rate(
				"""
                (() => {
                    const selectors = [
                        "iframe[src*='cloudflare']",
                        "iframe[src*='turnstile']",
                    ];
                    for (const sel of selectors) {
                        const el = document.querySelector(sel);
                        if (!el) continue;
                        const r = el.getBoundingClientRect();
                        if (r.width === 0 || r.height === 0) continue;
                        return { top: r.top, left: r.left, width: r.width, height: r.height };
                    }
                    return null;
                })()
                """
			)

			if rects:
				break
			await asyncio.sleep(Sleep.POLL)

		if not rects:
			logger.warning(
				"Turnstile iframe did not load within %ds", CAPTCHA_TIMEOUT_SECONDS
			)
			return False

		win_pos = await page.rate("({ sx: window.screenX, sy: window.screenY })")

		target_x = (
			win_pos["sx"] + rects["left"] + rects["width"] * random.uniform(0.15, 0.35)
		)
		target_y = (
			win_pos["sy"] + rects["top"] + rects["height"] * random.uniform(0.40, 0.60)
		)

		logger.info(
			"Clicking Turnstile at screen coords (%.0f, %.0f)", target_x, target_y
		)
		human_click(int(target_x), int(target_y))

		await asyncio.sleep(random.uniform(*Sleep.MEDIUM))

		if not await detect_cloudflare_challenge(page):
			logger.info("Captcha auto-solved successfully")
			return True

		logger.warning("Auto-solve attempt did not resolve captcha")
		return False
	except Exception as e:
		logger.warning("Auto-solve failed with error: %s", e)
		return False


async def wait_for_captcha_resolution(
	page, timeout: int, check_interval: int = 1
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
