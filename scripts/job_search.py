import json
import urllib.parse
from pathlib import Path
from typing import Any

import nodriver

from scripts.browser_manager import browser_session
from scripts.browser_utils import (
	Sleep,
	ensure_page_cleared,
	human_sleep,
	wait_for_with_retry,
)
from scripts.config import BASE_URL, DEFAULT_PROFILE, IndeedURL, Selector
from scripts.json_extractor import build_job_url, extract_job_cards
from scripts.logger import get_logger, setup_logging
from scripts.outputs import (
	build_search_output,
	get_search_output_file,
	get_timestamp,
	write_json,
)
from scripts.search_profile import build_profile_key, validate_profiles


logger = get_logger("job_search")


PROFILES_FILE = (
	Path(__file__).resolve().parent.parent / "input" / "search_profiles.json"
)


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
	"""Build a job entry dict from a mosaic job card result."""
	jk = result.get("jobkey", "")
	return {
		"jk": jk,
		"title": result.get("title"),
		"company": result.get("company"),
		"location": result.get("formattedLocation"),
		"salary": result.get("salarySnippet", {}).get("text"),
		"posted": result.get("formattedRelativeTime"),
		"job_type": result.get("jobTypes"),
		"remote": result.get("remoteLocation"),
		"easy_apply": result.get("indeedApplyEnabled"),
		"url": build_job_url(jk),
		"snippet": result.get("snippet"),
		"search_profile": profile_key,
		"page": page,
	}


def _save_output(
	output_file: Path,
	job_list: list[dict[str, Any]],
	jobs_per_profile: dict[str, int],
	duplicates_skipped: int,
	run_started_at: str,
	profiles: list[dict[str, Any]],
) -> None:
	output = build_search_output(
		run_started_at,
		profiles,
		job_list,
		jobs_per_profile,
		duplicates_skipped,
		DEFAULT_PROFILE,
	)
	write_json(output_file, output)


async def run_single_search(
	page,
	search_profile: dict[str, Any],
	seen_job_keys: set[str],
	job_list: list[dict[str, Any]],
	jobs_per_profile: dict[str, int],
) -> tuple[int, int]:
	profile_key = build_profile_key(search_profile)
	max_pages = search_profile["max_pages"]
	results_per_page = search_profile["results_per_page"]
	new_jobs_count = 0
	duplicates_on_page = 0

	for current_page in range(max_pages):
		search_params = build_search_params(search_profile, current_page)
		search_url = f"{BASE_URL}/{IndeedURL.JOBS_SEARCH_PATH}{urllib.parse.urlencode(search_params)}"

		logger.info("[%s] Page %d", profile_key, current_page + 1)
		await page.get(search_url)

		await ensure_page_cleared(page)

		element = await wait_for_with_retry(page, Selector.JOB_LINK)
		if element is None:
			await human_sleep(Sleep.MEDIUM)
			continue

		html = await page.rate("document.documentElement.outerHTML")
		job_results = extract_job_cards(html)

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
			await wait_for_with_retry(page, Selector.JOB_LINK)

	jobs_per_profile[profile_key] = new_jobs_count
	return new_jobs_count, duplicates_on_page


async def search_ids() -> None:
	profiles_file = PROFILES_FILE
	if not profiles_file.exists():
		raise FileNotFoundError(
			f"search_profiles.json not found at {profiles_file}. "
			"Create it with your search profiles."
		)

	with profiles_file.open(encoding="utf-8") as f:
		raw_profiles = json.load(f)

	validated_profiles = validate_profiles(raw_profiles)
	profile_keys = [build_profile_key(p) for p in raw_profiles]

	output_file = get_search_output_file()

	job_list: list[dict[str, Any]] = []
	seen_job_keys: set[str] = set()
	jobs_per_profile: dict[str, int] = {}
	duplicates_skipped = 0
	run_started_at = get_timestamp()

	try:
		async with browser_session(BASE_URL) as (_, page):
			for idx, profile in enumerate(validated_profiles):
				profile_key = profile_keys[idx]
				logger.info(
					"Profile %d/%d: %s", idx + 1, len(validated_profiles), profile_key
				)

				try:
					new_jobs, dupes = await run_single_search(
						page,
						profile,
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
					raw_profiles,
				)
				logger.info("Incremental save: %d jobs", len(job_list))

			logger.info(
				"All searches complete. %d unique jobs saved to %s",
				len(job_list),
				output_file,
			)

	except Exception as error:
		logger.error("Critical Error: %s", error)


if __name__ == "__main__":
	setup_logging()
	nodriver.loop().run_until_complete(search_ids())
