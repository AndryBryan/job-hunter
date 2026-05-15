import asyncio
import random
import time

import nodriver.cdp as cdp

from scripts.config import Sleep
from scripts.logger import get_logger


logger = get_logger("captcha_handler")

CLOUDFLARE_JS_CHECK = """
(() => {
    if (document.querySelector("iframe[src*='cloudflare'], iframe[src*='turnstile'], input[name='cf-turnstile-response']")) return true;
    const text = document.body?.innerText?.toLowerCase() || "";
    return /verify you are human|checking your browser|cloudflare|just a moment/.test(text);
})()
"""


def _raw_cdp_command(method: str, params: dict):
	yield {"method": method, "params": params}


async def detect_cloudflare_challenge(page) -> bool:
	try:
		result = await page.evaluate(CLOUDFLARE_JS_CHECK)
		if result:
			logger.debug("Captcha detected")
		else:
			logger.debug("No captcha detected")
		return bool(result)
	except Exception as e:
		logger.debug("Error detecting captcha: %s", e)
		return False


async def _find_turnstile_iframe(page) -> dict | None:
	try:
		doc = await page.send(cdp.dom.get_document(depth=-1, pierce=True))
	except Exception:
		logger.debug("CDP getDocument failed")
		return None

	def _search(node):
		if node.node_name == "IFRAME" and node.attributes:
			attrs = dict(zip(node.attributes[::2], node.attributes[1::2], strict=True))
			if "turnstile" in attrs.get("src", ""):
				return node
		for sr in node.shadow_roots or []:
			result = _search(sr)
			if result:
				return result
		for child in node.children or []:
			result = _search(child)
			if result:
				return result
		return None

	iframe = _search(doc)
	if not iframe:
		logger.debug("Turnstile iframe not found via CDP")
		return None

	try:
		box = await page.send(cdp.dom.get_box_model(node_id=iframe.node_id))
	except Exception:
		logger.debug("Failed to get box model for iframe")
		return None

	content = list(box.content)
	return {
		"left": content[0],
		"top": content[1],
		"width": content[2] - content[0],
		"height": content[5] - content[1],
	}


async def _apply_stealth_patches(page) -> None:
	"""Register stealth patches on all future documents in this page.

	Must be called BEFORE navigating to the target URL so the patches fire
	on the first document load.
	"""
	try:
		await page.send(
			cdp.page.add_script_to_evaluate_on_new_document(
				source="Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
			)
		)
		logger.debug("Stealth patches registered")
	except Exception as e:
		logger.debug("Failed to register stealth patches: %s", e)


async def _cdp_click_with_screen(page, x: float, y: float):
	"""Dispatch a CDP mouse click with realistic screenX/screenY coordinates.

	Chrome's Input.dispatchMouseEvent defaults screenX/screenY to viewport
	coordinates (x/y), which Turnstile detects as anomalous. This reads the
	actual window position and chrome height, then sends explicit screen
	coordinates matching a real physical mouse.
	"""
	scr_x, _ = await page.send(
		cdp.runtime.evaluate("window.screenX", return_by_value=True)
	)
	scr_y, _ = await page.send(
		cdp.runtime.evaluate("window.screenY", return_by_value=True)
	)
	inner_h, _ = await page.send(
		cdp.runtime.evaluate("window.innerHeight", return_by_value=True)
	)
	outer_h, _ = await page.send(
		cdp.runtime.evaluate("window.outerHeight", return_by_value=True)
	)
	chrome_height = int(outer_h.value) - int(inner_h.value)
	screen_x = x + int(scr_x.value)
	screen_y = y + int(scr_y.value) + chrome_height

	if screen_y < 200:
		screen_y = y + 200

	logger.info(
		"Click at viewport (%.0f, %.0f) → screen (%.0f, %.0f)",
		x,
		y,
		screen_x,
		screen_y,
	)

	await page.send(
		_raw_cdp_command(
			"Input.dispatchMouseEvent",
			{
				"type": "mouseMoved",
				"x": x - 50,
				"y": y - 20,
			},
		)
	)
	await asyncio.sleep(random.uniform(0.05, 0.12))

	await page.send(
		_raw_cdp_command(
			"Input.dispatchMouseEvent",
			{
				"type": "mousePressed",
				"x": x,
				"y": y,
				"button": "left",
				"buttons": 1,
				"clickCount": 1,
				"screenX": screen_x,
				"screenY": screen_y,
			},
		)
	)
	await asyncio.sleep(random.uniform(0.02, 0.05))

	await page.send(
		_raw_cdp_command(
			"Input.dispatchMouseEvent",
			{
				"type": "mouseReleased",
				"x": x,
				"y": y,
				"button": "left",
				"buttons": 1,
				"clickCount": 1,
				"screenX": screen_x,
				"screenY": screen_y,
			},
		)
	)


async def auto_solve_turnstile(page) -> bool:
	"""Attempt to auto-solve a Cloudflare Turnstile checkbox via CDP.

	Locates the Turnstile iframe in the DOM using CDP piercing, then clicks
	the checkbox region with realistic screen coordinates.

	Returns True if the challenge was resolved, False otherwise.
	"""
	logger.info("Attempting CDP auto-solve...")
	try:
		rect = await _find_turnstile_iframe(page)

		if not rect:
			logger.warning("Turnstile iframe not found")
			return False

		click_x = rect["left"] + 40
		click_y = rect["top"] + rect["height"] * 0.5

		logger.info("Clicking Turnstile at viewport (%.0f, %.0f)", click_x, click_y)

		await _cdp_click_with_screen(page, click_x, click_y)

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
