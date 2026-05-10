import asyncio
import json
import os
import random
import re
import unicodedata
import urllib.parse
from contextlib import suppress
from datetime import datetime
from pathlib import Path

import nodriver
from dotenv import load_dotenv


load_dotenv()

SEARCH_QUERY = os.environ["SEARCH_QUERY"]
LOCATION = os.environ["LOCATION"]
MAX_PAGES = int(os.environ["MAX_PAGES"])
BASE_URL = os.environ["BASE_URL"]
HEADLESS = os.environ["HEADLESS"].lower() == "true"
RADIUS = os.environ["RADIUS"]
SORT = os.environ["SORT"]
FROMAGE = os.environ["FROMAGE"]
LOGIN_EMAIL = os.environ["LOGIN_EMAIL"]
LOGIN_PASSWORD = os.environ["LOGIN_PASSWORD"]
LOGIN_URL = os.environ["LOGIN_URL"]


JOBS_PER_PAGE = 15


class Sleep:
	SHORT = (5, 7)
	MEDIUM = (7, 10)


TIMEOUT = 20


class Selector:
	GOOGLE_EMAIL_INPUT = 'input[name="identifier"]'
	GOOGLE_PASSWORD_INPUT = 'input[type="password"]'
	JOB_LINK = "a[data-jk]"


async def human_sleep(config: tuple):
	min_sec, max_sec = config
	duration = random.uniform(min_sec, max_sec)
	await asyncio.sleep(duration)


async def find_button_by_text(page, text: str):
	all_buttons = await page.find_all("button")
	for btn in all_buttons:
		btn_text = btn.text.strip() if btn.text else ""
		if text in btn_text:
			return btn
	return None


async def wait_and_sleep(page, selector: str, timeout: int = 10):
	element = None
	with suppress(Exception):
		element = await page.wait_for(selector, timeout=timeout)
	if element is None:
		print(f"[WARN] wait_and_sleep: selector '{selector}' not found")
	await human_sleep(Sleep.SHORT)
	return element


async def wait_for_condition(condition_fn, timeout: int = 10):
	start = asyncio.get_event_loop().time()
	while not condition_fn():
		if asyncio.get_event_loop().time() - start > timeout:
			raise TimeoutError("Condition not met")
		await asyncio.sleep(0.5)
	await human_sleep(Sleep.SHORT)


def sanitize_for_filename(text: str) -> str:
	normalized = unicodedata.normalize("NFKD", text)
	ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
	return (
		"".join(char for char in ascii_text if char.isalnum() or char in (" ", "-"))
		.replace(" ", "-")
		.lower()
	)


def create_job_entry(result: dict, page: int) -> dict:
	return {
		"jk": result.get("jobkey"),
		"title": result.get("title"),
		"company": result.get("company"),
		"location": result.get("formattedLocation"),
		"salary": result.get("salarySnippet", {}).get("text"),
		"posted": result.get("formattedRelativeTime"),
		"job_type": result.get("jobTypes"),
		"remote": result.get("remoteLocation"),
		"easy_apply": result.get("indeedApplyEnabled"),
		"url": f"https://www.indeed.com/viewjob?jk={result.get('jobkey')}",
		"snippet": result.get("snippet"),
		"page": page,
	}


def build_search_params(page_number: int) -> dict:
	return {
		"q": SEARCH_QUERY,
		"l": LOCATION,
		"radius": RADIUS,
		"sort": SORT,
		"fromage": FROMAGE,
		"start": page_number * JOBS_PER_PAGE,
	}


def get_output_file_path():
	sanitized_query = sanitize_for_filename(SEARCH_QUERY)
	sanitized_location = sanitize_for_filename(LOCATION)
	date_string = datetime.now().strftime("%d-%m-%Y")
	filename = f"JOBS_{sanitized_query}_{sanitized_location}_{date_string}.json"

	output_dir = Path(__file__).parent.parent.resolve() / "output"
	output_dir.mkdir(parents=True, exist_ok=True)

	return output_dir / filename


def extract_mosaic_jobs(html):
	pattern = (
		r'window\.mosaic\.providerData\["mosaic-provider-jobcards"\]=(\{.*?\})\s*;'
	)
	match = re.search(pattern, html, re.DOTALL)
	if not match:
		return []

	data = json.loads(match.group(1))
	results = (
		data.get("metaData", {})
		.get("mosaicProviderJobCardsModel", {})
		.get("results", [])
	)
	return results


async def check_login_errors(page):
	error_selectors = [
		'[class*="error"]',
		'[class*="Error"]',
		'[data-testid="error"]',
		'span:has-text("Incorrect")',
		'span:has-text("Invalid")',
		'span:has-text("locked")',
	]
	for selector in error_selectors:
		try:
			element = await page.find(selector, timeout=2)
			if element:
				text = await element.get_property("textContent")
				if text:
					return f"Login error detected: {text.value}"
		except Exception as e:
			print(f"[WARN] check_login_errors: {type(e).__name__}: {e}")
			continue
	return None


async def login_to_indeed(browser):
	print("[LOGIN] Attempting to log in to Indeed via Google...")

	page = await browser.get(LOGIN_URL)
	await human_sleep(Sleep.SHORT)

	print("[LOGIN] Looking for Continue with Google button...")
	google_btn = await find_button_by_text(page, "Continue with Google")

	if not google_btn:
		raise RuntimeError("Continue with Google button not found")

	await google_btn.click()
	await wait_for_condition(lambda: len(browser.tabs) >= 2)

	if len(browser.tabs) < 2:
		raise RuntimeError("Google login tab not opened")

	google_tab = browser.tabs[1]
	print("[LOGIN] Switching to Google tab")

	print("[LOGIN] Looking for Google email input...")
	email_input = await google_tab.wait_for(
		Selector.GOOGLE_EMAIL_INPUT, timeout=TIMEOUT
	)
	await email_input.send_keys(LOGIN_EMAIL)
	print("[LOGIN] Google email entered")

	print("[LOGIN] Clicking Next...")
	next_btn = await find_button_by_text(google_tab, "Next")
	if not next_btn:
		raise RuntimeError("Next button not found")

	await next_btn.click()
	password_input = await wait_and_sleep(google_tab, Selector.GOOGLE_PASSWORD_INPUT)

	print("[LOGIN] Looking for Google password input...")
	if password_input is None:
		password_input = await google_tab.wait_for(
			Selector.GOOGLE_PASSWORD_INPUT, timeout=TIMEOUT
		)
	await password_input.send_keys(LOGIN_PASSWORD)
	print("[LOGIN] Google password entered")

	print("[LOGIN] Clicking Next to submit...")
	next_btn = await find_button_by_text(google_tab, "Next")
	if not next_btn:
		raise RuntimeError("Submit button not found")

	await next_btn.click()

	print("[LOGIN] Waiting for redirect to Indeed...")
	indeed_tab = browser.tabs[0]
	await wait_for_condition(lambda: "/auth" not in indeed_tab.url.lower())

	print("[LOGIN] Closing Google tab...")
	if len(browser.tabs) > 1:
		await google_tab.close()

	if "indeed.com" not in indeed_tab.url.lower():
		raise RuntimeError(
			f"Login verification failed: Redirected away from Indeed to '{indeed_tab.url}'"
		)
	print(f"[OK] Login successful! Indeed tab confirmed at: {indeed_tab.url}")
	return indeed_tab


async def discover_ids():
	output_file = get_output_file_path()

	browser = await nodriver.start(
		headless=HEADLESS,
	)

	jobs = []
	seen_jks = set()

	try:
		page = await login_to_indeed(browser)

		for current_page in range(MAX_PAGES):
			search_params = build_search_params(current_page)
			search_url = f"{BASE_URL}/jobs?{urllib.parse.urlencode(search_params)}"

			print(f"[LINK] Visiting Page {current_page + 1}")
			await page.get(search_url)

			try:
				await page.wait_for(Selector.JOB_LINK, timeout=TIMEOUT)
				await human_sleep(Sleep.SHORT)
			except Exception as e:
				print(f"[WARN] Error waiting for selector: {type(e).__name__}: {e}")
				await human_sleep(Sleep.MEDIUM)
				continue

			html = await page.evaluate("document.documentElement.outerHTML")
			job_results = extract_mosaic_jobs(html)

			if not job_results:
				print(f"[WARN] No mosaic data found on page {current_page + 1}")

			print(
				f"[INFO] {len(job_results)} Jobs extracted from page {current_page + 1}"
			)

			new_this_page = 0
			for result in job_results:
				jk = result.get("jobkey")
				if not jk or jk in seen_jks:
					continue
				seen_jks.add(jk)
				jobs.append(create_job_entry(result, current_page + 1))
				new_this_page += 1

			output = {
				"search_query": SEARCH_QUERY,
				"location": LOCATION,
				"discovered_at": datetime.now().strftime("%d_%m_%Y"),
				"jobs": jobs,
			}

			with output_file.open("w", encoding="utf-8") as f:
				json.dump(output, f, indent=4, ensure_ascii=False)

			print(f"[OK] {new_this_page} new jobs saved. Total unique: {len(jobs)}")

			if new_this_page < JOBS_PER_PAGE:
				print("[INFO] Last page reached (< {JOBS_PER_PAGE} new jobs)")
				await human_sleep(Sleep.MEDIUM)
				break

			if current_page < MAX_PAGES - 1:
				await wait_and_sleep(page, Selector.JOB_LINK)

	except Exception as error:
		print(f"[ERROR] Critical Error: {error}")
	finally:
		with suppress(Exception):
			browser.stop()


if __name__ == "__main__":
	nodriver.loop().run_until_complete(discover_ids())
