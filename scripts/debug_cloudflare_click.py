"""Debug script: test CDP click with explicit screenX/screenY on indeed Turnstile."""

import asyncio
import random

import nodriver
import nodriver.cdp as cdp

from scripts.captcha_handler import detect_cloudflare_challenge
from scripts.logger import get_logger, setup_logging


logger = get_logger("debug_cf_click")

TEST_URL = "https://br.indeed.com/empregos?q=engenheiro&l=Rio+de+Janeiro&limit=50"


def _raw_cdp_command(method: str, params: dict):
	yield {"method": method, "params": params}


async def _find_turnstile_iframe(page) -> dict | None:
	try:
		doc = await page.send(cdp.dom.get_document(depth=-1, pierce=True))
	except Exception:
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
		return None

	try:
		box = await page.send(cdp.dom.get_box_model(node_id=iframe.node_id))
	except Exception:
		return None

	content = list(box.content)
	return {
		"left": content[0],
		"top": content[1],
		"width": content[2] - content[0],
		"height": content[5] - content[1],
	}


async def _cdp_click_with_screen(page, x: float, y: float):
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
		"Click at viewport (%.0f, %.0f) → screen (%.0f, %.0f)", x, y, screen_x, screen_y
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


async def main():
	setup_logging()
	logger.info("=== Indeed Turnstile test ===")

	browser = await nodriver.start(
		headless=False,
		browser_args=["--enable-features=IsolateOrigins,site-per-process"],
	)
	page = await browser.get(TEST_URL)
	await page.send(
		cdp.page.add_script_to_evaluate_on_new_document(
			source="Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
		)
	)
	await page.get(TEST_URL)
	await asyncio.sleep(5)

	rect = await _find_turnstile_iframe(page)
	if not rect:
		logger.warning("Turnstile iframe not found — challenge already resolved?")
		resolved = not await detect_cloudflare_challenge(page)
		logger.info("Challenge present: %s", not resolved)
		browser.stop()
		return

	logger.info(
		"IFRAME at viewport: left=%.0f top=%.0f w=%.0f h=%.0f",
		rect["left"],
		rect["top"],
		rect["width"],
		rect["height"],
	)

	cx = rect["left"] + 40
	cy = rect["top"] + rect["height"] * 0.5
	await _cdp_click_with_screen(page, cx, cy)

	await asyncio.sleep(5)

	still_present = await detect_cloudflare_challenge(page)
	logger.info("Result: challenge_solved=%s", not still_present)
	browser.stop()


if __name__ == "__main__":
	nodriver.loop().run_until_complete(main())
