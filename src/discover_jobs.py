import asyncio
import json
import logging
import os
import random
import re
import urllib.parse
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import nodriver
from dotenv import load_dotenv

from captcha_handler import detect_cloudflare_challenge, wait_for_captcha_resolution


logger = logging.getLogger("discover_jobs")
handler = logging.StreamHandler()
handler.setFormatter(logging.Formatter("[%(levelname)s] %(message)s"))
logger.addHandler(handler)
logger.setLevel(logging.INFO)


load_dotenv()

BASE_URL = os.environ["BASE_URL"]
HEADLESS = os.environ["HEADLESS"].lower() == "true"
LOGIN_EMAIL = os.environ["LOGIN_EMAIL"]
LOGIN_PASSWORD = os.environ["LOGIN_PASSWORD"]
LOGIN_URL = os.environ["LOGIN_URL"]

PROFILES_FILE = Path(__file__).parent / "search_profiles.json"
BROWSER_PROFILE_DIR = Path(__file__).parent.parent / ".browser_profile"
JOB_URL_DOMAIN = BASE_URL.split("://")[-1]

DEFAULT_PROFILE: dict[str, Any] = {
	"radius": 100,
	"days_back": 14,
	"sort": "date",
	"max_pages": 100,
	"job_type": None,
	"site_type": "all",
	"results_per_page": 50,
}

SORT_OPTIONS = {"relevance", "date"}
SITE_TYPE_OPTIONS = {"all", "jobsite", "employer"}
JOB_TYPE_OPTIONS = {
	"efetivo",
	"temporario",
	"freelancer",
	"estagio",
	"trainee",
	"meio_periodo",
	"tempo_integral",
	"autonomo",
	"voluntario",
	"aprendiz",
	"comissionado",
}


def _convert_to_int(value: Any, field_name: str, profile_idx: int) -> int | None:
	if value is None:
		return None
	if isinstance(value, int):
		return value
	if isinstance(value, str):
		try:
			return int(value)
		except ValueError as err:
			raise ValueError(
				f"Profile {profile_idx}: '{field_name}' must be an integer, got '{value}'"
			) from err
	raise ValueError(
		f"Profile {profile_idx}: '{field_name}' must be an integer, got {type(value).__name__}"
	)


def validate_profiles(profiles: list[dict[str, Any]]) -> None:
	if not profiles:
		raise ValueError("search_profiles.json is empty.")

	for idx, profile in enumerate(profiles):
		if not profile.get("query"):
			raise ValueError(f"Profile {idx}: 'query' is required and cannot be empty.")
		if not profile.get("location"):
			raise ValueError(
				f"Profile {idx}: 'location' is required and cannot be empty."
			)

		if not isinstance(profile["query"], str) or not profile["query"].strip():
			raise ValueError(f"Profile {idx}: 'query' must be a non-empty string.")

		if not isinstance(profile["location"], str) or not profile["location"].strip():
			raise ValueError(f"Profile {idx}: 'location' must be a non-empty string.")

		radius = _convert_to_int(profile.get("radius"), "radius", idx)
		if radius is not None and radius < 0:
			raise ValueError(
				f"Profile {idx}: 'radius' must be a positive integer, got {radius}"
			)
		if radius is not None:
			profile["radius"] = radius

		days_back = _convert_to_int(profile.get("days_back"), "days_back", idx)
		if days_back is not None and days_back < 0:
			raise ValueError(
				f"Profile {idx}: 'days_back' must be a positive integer, got {days_back}"
			)
		if days_back is not None:
			profile["days_back"] = days_back

		max_pages = _convert_to_int(profile.get("max_pages"), "max_pages", idx)
		if max_pages is not None and max_pages < 1:
			raise ValueError(
				f"Profile {idx}: 'max_pages' must be at least 1, got {max_pages}"
			)
		if max_pages is not None:
			profile["max_pages"] = max_pages

		results_per_page = _convert_to_int(
			profile.get("results_per_page"), "results_per_page", idx
		)
		if results_per_page is not None and results_per_page < 1:
			raise ValueError(
				f"Profile {idx}: 'results_per_page' must be at least 1, got {results_per_page}"
			)
		if results_per_page is not None:
			profile["results_per_page"] = results_per_page

		sort = profile.get("sort")
		if sort is not None and sort not in SORT_OPTIONS:
			raise ValueError(
				f"Profile {idx}: 'sort' must be one of {sorted(SORT_OPTIONS)}, got '{sort}'"
			)

		site_type = profile.get("site_type")
		if site_type is not None and site_type not in SITE_TYPE_OPTIONS:
			raise ValueError(
				f"Profile {idx}: 'site_type' must be one of {sorted(SITE_TYPE_OPTIONS)}, got '{site_type}'"
			)

		job_type = profile.get("job_type")
		if job_type is not None and job_type not in JOB_TYPE_OPTIONS:
			raise ValueError(
				f"Profile {idx}: 'job_type' must be one of {sorted(JOB_TYPE_OPTIONS)}, got '{job_type}'"
			)


class Sleep:
	SHORT = (5, 7)
	MEDIUM = (7, 10)


TIMEOUT = 20
MAX_WAIT_RETRIES = 3
CAPTCHA_TIMEOUT_SECONDS = 60


class Selector:
	GOOGLE_EMAIL_INPUT = 'input[name="identifier"]'
	GOOGLE_PASSWORD_INPUT = 'input[type="password"]'
	JOB_LINK = "a[data-jk]"


async def human_sleep(config: tuple[float, float]) -> None:
	min_sec, max_sec = config
	duration = random.uniform(min_sec, max_sec)
	await asyncio.sleep(duration)


async def wait_for_with_retry(
	page,
	selector: str,
	timeout: int = TIMEOUT,
) -> Any | None:
	for attempt in range(MAX_WAIT_RETRIES):
		try:
			element = await page.wait_for(selector, timeout=timeout)
			await human_sleep(Sleep.SHORT)
			return element
		except Exception as e:
			if attempt < MAX_WAIT_RETRIES - 1:
				logger.warning(
					"Attempt %d/%d failed for '%s': %s",
					attempt + 1,
					MAX_WAIT_RETRIES,
					selector,
					type(e).__name__,
				)
	logger.warning(
		"Selector '%s' not found after %d attempts", selector, MAX_WAIT_RETRIES
	)
	return None


async def find_button_by_text(page, text: str) -> Any | None:
	all_buttons = await page.find_all("button")
	for btn in all_buttons:
		btn_text = btn.text.strip() if btn.text else ""
		if text in btn_text:
			return btn
	return None


async def wait_and_sleep(page, selector: str) -> Any | None:
	return await wait_for_with_retry(page, selector)


async def wait_for_condition(
	condition_fn: Callable[[], bool], timeout: int = 10
) -> None:
	loop = asyncio.get_running_loop()
	start = loop.time()
	while not condition_fn():
		if loop.time() - start > timeout:
			raise TimeoutError("Condition not met")
		await asyncio.sleep(1)
	await human_sleep(Sleep.SHORT)


def build_search_params(
	search_profile: dict[str, Any], page_number: int
) -> dict[str, Any]:
	params: dict[str, Any] = {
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

	if page_number > 0:
		params["start"] = page_number * search_profile["results_per_page"]

	return params


def create_job_entry(
	result: dict[str, Any], page: int, profile_key: str
) -> dict[str, Any]:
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
		"url": f"https://{JOB_URL_DOMAIN}/viewjob?jk={result.get('jobkey')}",
		"snippet": result.get("snippet"),
		"search_profile": profile_key,
		"page": page,
	}


def get_output_file_path() -> Path:
	date_string = datetime.now().strftime("%d-%m-%Y")
	filename = f"JOBS_AGGREGATE_{date_string}.json"

	output_dir = Path(__file__).parent.parent.resolve() / "output"
	output_dir.mkdir(parents=True, exist_ok=True)

	return output_dir / filename


def extract_mosaic_jobs(html: str) -> list[dict[str, Any]]:
	pattern = (
		r'window\.mosaic\.providerData\["mosaic-provider-jobcards"\]=(\{.*?\})\s*;'
	)
	match = re.search(pattern, html, re.DOTALL)
	if not match:
		return []

	try:
		data = json.loads(match.group(1))
	except json.JSONDecodeError:
		logger.warning("Failed to parse mosaic job data as JSON")
		return []

	results = (
		data.get("metaData", {})
		.get("mosaicProviderJobCardsModel", {})
		.get("results", [])
	)
	return results


def _build_output(
	job_list: list[dict[str, Any]],
	jobs_per_profile: dict[str, int],
	duplicates_skipped: int,
	run_started_at: str,
) -> dict[str, Any]:
	return {
		"run_at": run_started_at,
		"profiles": [{**DEFAULT_PROFILE, **p} for p in _loaded_profiles],
		"stats": {
			"total_unique_jobs": len(job_list),
			"by_profile": jobs_per_profile,
			"duplicates_skipped": duplicates_skipped,
		},
		"jobs": job_list,
	}


_loaded_profiles: list[dict[str, Any]] = []


async def check_logged_in(browser) -> bool:
	logger.info("Checking login status...")
	page = await browser.get(BASE_URL)
	await human_sleep(Sleep.MEDIUM)

	if await detect_cloudflare_challenge(page):
		await wait_for_captcha_resolution(page, CAPTCHA_TIMEOUT_SECONDS)

	is_logged_in = await page.evaluate(
		"window.mosaic?.initialData?.isLoggedIn ?? false"
	)
	logger.info("Login status: %s", is_logged_in)
	return is_logged_in


async def login_to_indeed(browser) -> Any:
	logger.info("Attempting to log in to Indeed via Google...")

	page = await browser.get(LOGIN_URL)
	await human_sleep(Sleep.SHORT)

	if await detect_cloudflare_challenge(page):
		await wait_for_captcha_resolution(page, CAPTCHA_TIMEOUT_SECONDS)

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
	email_input = await wait_for_with_retry(google_tab, Selector.GOOGLE_EMAIL_INPUT)
	if email_input is None:
		raise RuntimeError("Google email input not found")
	await email_input.send_keys(LOGIN_EMAIL)
	logger.info("Google email entered")

	logger.info("Clicking Next...")
	next_btn = await find_button_by_text(google_tab, "Next")
	if not next_btn:
		raise RuntimeError("Next button not found")

	await next_btn.click()
	password_input = await wait_and_sleep(google_tab, Selector.GOOGLE_PASSWORD_INPUT)

	logger.info("Looking for Google password input...")
	if password_input is None:
		password_input = await wait_for_with_retry(
			google_tab, Selector.GOOGLE_PASSWORD_INPUT
		)
		if password_input is None:
			raise RuntimeError("Google password input not found")
	await password_input.send_keys(LOGIN_PASSWORD)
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


async def run_single_search(
	page,
	search_profile: dict[str, Any],
	seen_job_keys: set[str],
	job_list: list[dict[str, Any]],
	jobs_per_profile: dict[str, int],
) -> tuple[int, int]:
	profile_key = f"{search_profile['query']}:{search_profile['location']}"
	max_pages = search_profile["max_pages"]
	results_per_page = search_profile["results_per_page"]
	new_jobs_count = 0
	duplicates_on_page = 0

	for current_page in range(max_pages):
		search_params = build_search_params(search_profile, current_page)
		search_url = f"{BASE_URL}/jobs?{urllib.parse.urlencode(search_params)}"

		logger.info("[%s] Page %d", profile_key, current_page + 1)
		await page.get(search_url)

		if await detect_cloudflare_challenge(page):
			await wait_for_captcha_resolution(page, CAPTCHA_TIMEOUT_SECONDS)

		element = await wait_for_with_retry(page, Selector.JOB_LINK)
		if element is None:
			await human_sleep(Sleep.MEDIUM)
			continue

		html = await page.evaluate("document.documentElement.outerHTML")
		job_results = extract_mosaic_jobs(html)

		if not job_results:
			logger.warning("No mosaic data found on page %d", current_page + 1)

		logger.info(
			"[%s] %d jobs extracted from page %d",
			profile_key,
			len(job_results),
			current_page + 1,
		)

		page_new = 0
		for result in job_results:
			jk = result.get("jobkey")
			if not jk:
				logger.debug(
					"Skipping result with no jobkey on page %d", current_page + 1
				)
				continue
			if jk in seen_job_keys:
				duplicates_on_page += 1
				continue
			seen_job_keys.add(jk)
			job_list.append(create_job_entry(result, current_page + 1, profile_key))
			page_new += 1
			new_jobs_count += 1

		logger.info(
			"[%s] %d new jobs. Total unique: %d",
			profile_key,
			page_new,
			len(job_list),
		)

		if page_new < results_per_page:
			logger.info("[%s] Last page reached", profile_key)
			await human_sleep(Sleep.MEDIUM)
			break

		if current_page < max_pages - 1:
			await wait_and_sleep(page, Selector.JOB_LINK)

	jobs_per_profile[profile_key] = new_jobs_count
	return new_jobs_count, duplicates_on_page


def _save_output(
	output_file: Path,
	job_list: list[dict[str, Any]],
	jobs_per_profile: dict[str, int],
	duplicates_skipped: int,
	run_started_at: str,
) -> None:
	output = _build_output(
		job_list, jobs_per_profile, duplicates_skipped, run_started_at
	)
	with output_file.open("w", encoding="utf-8") as f:
		json.dump(output, f, indent=4, ensure_ascii=False)


async def discover_ids() -> None:
	global _loaded_profiles

	profiles_file = PROFILES_FILE
	if not profiles_file.exists():
		raise FileNotFoundError(
			f"search_profiles.json not found at {profiles_file}. "
			"Create it with your search profiles."
		)

	with profiles_file.open(encoding="utf-8") as f:
		_loaded_profiles = json.load(f)

	validate_profiles(_loaded_profiles)

	output_file = get_output_file_path()
	BROWSER_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
	browser = await nodriver.start(
		headless=HEADLESS, user_data_dir=str(BROWSER_PROFILE_DIR)
	)

	job_list: list[dict[str, Any]] = []
	seen_job_keys: set[str] = set()
	jobs_per_profile: dict[str, int] = {}
	duplicates_skipped = 0
	run_started_at = datetime.now().strftime("%d-%m-%Y_%H-%M")

	try:
		if await check_logged_in(browser):
			logger.info("Already logged in, using existing session")
			page = browser.tabs[0]
		else:
			logger.info("Not logged in, performing login")
			page = await login_to_indeed(browser)

		for idx, user_profile in enumerate(_loaded_profiles):
			profile_key = f"{user_profile['query']}:{user_profile['location']}"
			resolved_profile: dict[str, Any] = {**DEFAULT_PROFILE, **user_profile}
			logger.info(
				"Profile %d/%d: %s", idx + 1, len(_loaded_profiles), profile_key
			)

			try:
				new_jobs, dupes = await run_single_search(
					page,
					resolved_profile,
					seen_job_keys,
					job_list,
					jobs_per_profile,
				)
				duplicates_skipped += dupes
				logger.info("[%s] %d new jobs collected", profile_key, new_jobs)
			except Exception as error:
				logger.error("[%s] Search failed: %s", profile_key, error)
				continue

			_save_output(
				output_file,
				job_list,
				jobs_per_profile,
				duplicates_skipped,
				run_started_at,
			)
			logger.info("Incremental save: %d jobs", len(job_list))

		logger.info(
			"All searches complete. %d unique jobs saved to %s",
			len(job_list),
			output_file,
		)

	except Exception as error:
		logger.error("Critical Error: %s", error)
	finally:
		await asyncio.sleep(1)
		for tab in list(browser.tabs):
			try:
				await tab.close()
			except Exception as e:
				logger.warning("Failed to close tab: %s", e)
		await asyncio.sleep(1)
		try:
			browser.stop()
		except Exception as e:
			logger.warning("Failed to stop browser: %s", e)


if __name__ == "__main__":
	nodriver.loop().run_until_complete(discover_ids())
