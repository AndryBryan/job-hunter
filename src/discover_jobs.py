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

BASE_URL = os.environ["BASE_URL"]
HEADLESS = os.environ["HEADLESS"].lower() == "true"
LOGIN_EMAIL = os.environ["LOGIN_EMAIL"]
LOGIN_PASSWORD = os.environ["LOGIN_PASSWORD"]
LOGIN_URL = os.environ["LOGIN_URL"]

PROFILES_FILE = Path(__file__).parent / "search_profiles.json"

DEFAULT_PROFILE = {
	"radius": 100,
	"days_back": 14,
	"sort": "date",
	"max_pages": 100,
	"job_type": None,
	"site_type": "all",
	"results_per_page": 50,
}


class Sleep:
	SHORT = (5, 7)
	MEDIUM = (7, 10)


TIMEOUT = 20
MAX_WAIT_RETRIES = 3


class Selector:
	GOOGLE_EMAIL_INPUT = 'input[name="identifier"]'
	GOOGLE_PASSWORD_INPUT = 'input[type="password"]'
	JOB_LINK = "a[data-jk]"


async def human_sleep(config: tuple):
	min_sec, max_sec = config
	duration = random.uniform(min_sec, max_sec)
	await asyncio.sleep(duration)


async def wait_for_with_retry(page, selector: str, timeout: int = TIMEOUT):
	for attempt in range(MAX_WAIT_RETRIES):
		try:
			element = await page.wait_for(selector, timeout=timeout)
			await human_sleep(Sleep.SHORT)
			return element
		except Exception as e:
			if attempt < MAX_WAIT_RETRIES - 1:
				print(
					f"[WARN] Attempt {attempt + 1}/{MAX_WAIT_RETRIES} failed for '{selector}': {type(e).__name__}"
				)
	print(f"[WARN] Selector '{selector}' not found after {MAX_WAIT_RETRIES} attempts")
	return None


async def find_button_by_text(page, text: str):
	all_buttons = await page.find_all("button")
	for btn in all_buttons:
		btn_text = btn.text.strip() if btn.text else ""
		if text in btn_text:
			return btn
	return None


async def wait_and_sleep(page, selector: str, timeout: int = 10):
	return await wait_for_with_retry(page, selector, timeout=timeout)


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


def build_search_params(search_profile: dict, page_number: int) -> dict:
	params = {
		"q": search_profile["query"],
		"l": search_profile["location"],
	}

	if search_profile.get("radius") is not None:
		params["radius"] = search_profile["radius"]
	if search_profile.get("days_back") is not None:
		params["fromage"] = search_profile["days_back"]
	if search_profile.get("sort"):
		params["sort"] = search_profile["sort"]
	if search_profile.get("job_type"):
		params["jt"] = search_profile["job_type"]
	if search_profile.get("site_type") and search_profile["site_type"] != "all":
		params["st"] = search_profile["site_type"]
	if search_profile.get("results_per_page"):
		params["limit"] = search_profile["results_per_page"]

	params["start"] = page_number * search_profile["results_per_page"]
	return params


def create_job_entry(result: dict, page: int, profile_key: str) -> dict:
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
		"search_profile": profile_key,
		"page": page,
	}


def get_output_file_path():
	date_string = datetime.now().strftime("%d-%m-%Y")
	filename = f"JOBS_AGGREGATE_{date_string}.json"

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


async def run_single_search(
	page,
	search_profile: dict,
	seen_job_keys: set,
	job_list: list,
	profile_stats: dict,
) -> int:
	profile_key = f"{search_profile['query']}:{search_profile['location']}"
	max_pages = search_profile["max_pages"]
	results_per_page = search_profile["results_per_page"]
	new_jobs_count = 0

	for current_page in range(max_pages):
		search_params = build_search_params(search_profile, current_page)
		search_url = f"{BASE_URL}/jobs?{urllib.parse.urlencode(search_params)}"

		print(f"[LINK] [{profile_key}] Page {current_page + 1}")
		await page.get(search_url)

		element = await wait_for_with_retry(page, Selector.JOB_LINK)
		if element is None:
			await human_sleep(Sleep.MEDIUM)
			continue

		html = await page.evaluate("document.documentElement.outerHTML")
		job_results = extract_mosaic_jobs(html)

		if not job_results:
			print(f"[WARN] No mosaic data found on page {current_page + 1}")

		print(
			f"[INFO] [{profile_key}] {len(job_results)} jobs extracted from page {current_page + 1}"
		)

		page_new = 0
		for result in job_results:
			jk = result.get("jobkey")
			if not jk or jk in seen_job_keys:
				continue
			seen_job_keys.add(jk)
			job_list.append(create_job_entry(result, current_page + 1, profile_key))
			page_new += 1
			new_jobs_count += 1

		print(
			f"[OK] [{profile_key}] {page_new} new jobs. Total unique: {len(job_list)}"
		)

		if page_new < results_per_page:
			print(f"[INFO] [{profile_key}] Last page reached")
			await human_sleep(Sleep.MEDIUM)
			break

		if current_page < max_pages - 1:
			await wait_and_sleep(page, Selector.JOB_LINK)

	profile_stats[profile_key] = new_jobs_count
	return new_jobs_count


async def discover_ids():
	profiles_file = PROFILES_FILE
	if not profiles_file.exists():
		raise FileNotFoundError(
			f"search_profiles.json not found at {profiles_file}. "
			"Create it with your search profiles."
		)

	with profiles_file.open(encoding="utf-8") as f:
		search_profiles = json.load(f)

	if not search_profiles:
		raise ValueError("search_profiles.json is empty.")

	for idx, profile in enumerate(search_profiles):
		if not profile.get("query"):
			raise ValueError(f"Profile {idx}: 'query' is required")
		if not profile.get("location"):
			raise ValueError(f"Profile {idx}: 'location' is required")

	output_file = get_output_file_path()
	browser = await nodriver.start(headless=HEADLESS)

	job_list = []
	seen_job_keys = set()
	profile_stats = {}
	duplicates_skipped = 0

	try:
		page = await login_to_indeed(browser)

		for idx, user_profile in enumerate(search_profiles):
			profile_key = f"{user_profile['query']}:{user_profile['location']}"
			resolved_profile = {**DEFAULT_PROFILE, **user_profile}
			print(f"\n[SEARCH] Profile {idx + 1}/{len(search_profiles)}: {profile_key}")

			try:
				new = await run_single_search(
					page,
					resolved_profile,
					seen_job_keys,
					job_list,
					profile_stats,
				)
				print(f"[DONE] [{profile_key}] {new} new jobs collected")
			except Exception as error:
				print(f"[ERROR] [{profile_key}] Search failed: {error}")
				continue

		output = {
			"run_at": datetime.now().strftime("%d-%m-%Y_%H-%M"),
			"profiles": [{**DEFAULT_PROFILE, **p} for p in search_profiles],
			"stats": {
				"total_unique_jobs": len(job_list),
				"by_profile": profile_stats,
				"duplicates_skipped": duplicates_skipped,
			},
			"jobs": job_list,
		}

		with output_file.open("w", encoding="utf-8") as f:
			json.dump(output, f, indent=4, ensure_ascii=False)

		print(
			f"\n[OK] All searches complete. {len(job_list)} unique jobs saved to {output_file}"
		)

	except Exception as error:
		print(f"[ERROR] Critical Error: {error}")
	finally:
		with suppress(Exception):
			browser.stop()


if __name__ == "__main__":
	nodriver.loop().run_until_complete(discover_ids())
