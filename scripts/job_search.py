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
from scripts.config import (
	BLACKLISTED_TITLE_WORDS,
	INDEED_BASE_URL,
	MAX_PAGES,
	WHITELISTED_JOB_TYPES,
	IndeedURL,
	Selector,
)
from scripts.filters import filter_by_blacklist, filter_by_field
from scripts.json_extractor import build_job_url, extract_job_cards
from scripts.logger import get_logger, setup_logging
from scripts.outputs import (
	build_search_output,
	get_search_output_file,
	get_timestamp,
	load_json_safe,
	write_json,
)
from scripts.search_profile import build_profile_key, validate_profiles


logger = get_logger("job_search")

PROFILES_FILE = (
	Path(__file__).resolve().parent.parent / "input" / "search_profiles.json"
)


def get_todays_job_cards_file():
	"""Get today's JOB_CARDS file if it exists."""
	from scripts.outputs import get_search_output_file

	output_file = get_search_output_file()
	return output_file if output_file.exists() else None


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
	if search_profile.get("results_per_page") is not None:
		params["limit"] = search_profile["results_per_page"]

	if page_number > 0:
		page_size = search_profile.get("results_per_page", 15)
		params["start"] = page_number * page_size

	return params


def create_job_entry(
	result: dict[str, Any], query: str, _profile_key: str
) -> dict[str, Any]:
	"""Build a job entry dict from a mosaic job card result."""
	jk = result.get("jobkey", "")
	return {
		"jk": jk,
		"title": result.get("title"),
		"location": result.get("formattedLocation"),
		"posted": result.get("formattedRelativeTime"),
		"job_type": result.get("jobTypes"),
		"remote": result.get("remoteLocation"),
		"easy_apply": result.get("indeedApplyEnabled"),
		"url": build_job_url(jk),
		"query": query,
	}


def _save_output(
	output_file: Path,
	job_list: list[dict[str, Any]],
	duplicates_skipped: int,
	run_started_at: str,
	blacklisted_titles_removed: int = 0,
	failed_searches: list[dict[str, str]] | None = None,
	query_all_jks: dict[str, set[str]] | None = None,
) -> None:
	output = build_search_output(
		run_started_at,
		job_list,
		duplicates_skipped,
		blacklisted_titles_removed,
		failed_searches,
		query_all_jks,
	)
	write_json(output_file, output)


async def process_failed_urls(
	page,
	failed_entries: list[dict[str, str]],
	seen_job_keys: set[str],
	job_list: list[dict[str, Any]],
	_jobs_per_profile: dict[str, dict[str, int]],
	_duplicates_skipped: int,
	query_all_jks: dict[str, set[str]],
	_is_logged_in: bool = True,
) -> tuple[list[dict[str, str]], int, int]:
	"""Process a list of failed URL entries and return new failed entries, new jobs count, and duplicates count."""
	all_failed_entries: list[dict[str, str]] = []
	new_jobs_count = 0
	duplicates_on_page = 0

	for entry in failed_entries:
		search_url = entry["url"]
		query = entry.get("query", "unknown")
		profile_key = entry.get("profile_key", "unknown")
		try:
			logger.info(f"Retrying failed URL: {search_url}")
			await page.get(search_url)
			await ensure_page_cleared(page)

			# Check for no results
			no_results = await page.query_selector(Selector.NO_RESULTS)
			if no_results:
				logger.warning("No jobs found (0 results)")
				await human_sleep(Sleep.MEDIUM)
				continue

			# Wait for job links
			element = await wait_for_with_retry(page, Selector.JOB_LINK)
			if element is None:
				logger.warning("No job links found after retries")
				all_failed_entries.append(entry)
				await human_sleep(Sleep.MEDIUM)
				continue

			# Extract job data
			html = await page.evaluate("document.documentElement.outerHTML")
			job_results = extract_job_cards(html)

			if not job_results:
				logger.warning("No job data found in page")
				all_failed_entries.append(entry)
				continue

			logger.info(f"{len(job_results)} jobs extracted from retry")

			# Process results
			page_new = 0
			for result in job_results:
				jk = result.get("jobkey")
				if not jk:
					logger.debug("Skipping result with no jobkey")
					continue
				query_all_jks.setdefault(query, set()).add(jk)
				if jk in seen_job_keys:
					duplicates_on_page += 1
					continue
				seen_job_keys.add(jk)

				job_list.append(create_job_entry(result, query, profile_key))
				page_new += 1
				new_jobs_count += 1

			logger.info(
				f"{page_new} new jobs from retry. Total unique: {len(job_list)}"
			)

		except Exception as error:
			if isinstance(error, ConnectionError):
				raise
			logger.error(f"Failed URL retry failed: {search_url} - {error}")
			all_failed_entries.append(entry)
			continue

	return all_failed_entries, new_jobs_count, duplicates_on_page


async def run_single_search(
	page,
	search_profile: dict[str, Any],
	seen_job_keys: set[str],
	job_list: list[dict[str, Any]],
	jobs_per_profile: dict[str, dict[str, int]],
	query_all_jks: dict[str, set[str]],
	is_logged_in: bool = True,
) -> tuple[int, int, list[dict[str, str]]]:
	profile_key = build_profile_key(search_profile)
	max_pages = MAX_PAGES if is_logged_in else 1
	results_per_page = search_profile.get("results_per_page", 15)
	new_jobs_count = 0
	duplicates_on_page = 0
	failed_urls: list[dict[str, str]] = []

	for current_page in range(max_pages):
		search_params = build_search_params(search_profile, current_page)
		search_url = f"{INDEED_BASE_URL}/{IndeedURL.JOBS_SEARCH_PATH}{urllib.parse.urlencode(search_params)}"

		try:
			logger.info("Page %d", current_page + 1)
			await page.get(search_url)

			await ensure_page_cleared(page)

			if current_page == 0:
				no_results = await page.query_selector(Selector.NO_RESULTS)
				if no_results:
					logger.warning("No jobs found (0 results)")
					await human_sleep(Sleep.MEDIUM)
					break

			element = await wait_for_with_retry(page, Selector.JOB_LINK)
			if element is None:
				logger.warning(
					"Page %d — no job links found after retries",
					current_page + 1,
				)
				failed_urls.append(
					{
						"url": search_url,
						"query": search_profile["query"],
						"profile_key": profile_key,
					}
				)
				await human_sleep(Sleep.MEDIUM)
				continue

			html = await page.evaluate("document.documentElement.outerHTML")
			job_results = extract_job_cards(html)

			if not job_results:
				logger.warning(
					"Page %d — no job data found in page",
					current_page + 1,
				)
				failed_urls.append(
					{
						"url": search_url,
						"query": search_profile["query"],
						"profile_key": profile_key,
					}
				)
				continue

			logger.info(
				"%d jobs extracted from page %d",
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
				query_all_jks.setdefault(search_profile["query"], set()).add(jk)
				if jk in seen_job_keys:
					duplicates_on_page += 1
					continue
				seen_job_keys.add(jk)
				job_list.append(
					create_job_entry(result, search_profile["query"], profile_key)
				)
				page_new += 1
				new_jobs_count += 1

			logger.info(
				"%d new jobs. Total unique: %d",
				page_new,
				len(job_list),
			)

			if page_new < results_per_page:
				logger.info("Last page reached")
				await human_sleep(Sleep.MEDIUM)
				break

			if current_page < max_pages - 1:
				await wait_for_with_retry(page, Selector.JOB_LINK)

		except Exception as error:
			if isinstance(error, ConnectionError):
				raise
			logger.error("Page %d failed: %s", current_page + 1, error)
			failed_urls.append(
				{
					"url": search_url,
					"query": search_profile["query"],
					"profile_key": profile_key,
				}
			)
			continue

	jobs_per_profile[profile_key] = {
		"new": new_jobs_count,
		"skipped": duplicates_on_page,
	}
	return new_jobs_count, duplicates_on_page, failed_urls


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
	profile_keys = [build_profile_key(p) for p in validated_profiles]

	output_file = get_search_output_file()

	# Check for existing file from today
	todays_file = get_todays_job_cards_file()
	retry_mode = False
	failed_urls_to_retry = []

	job_list: list[dict[str, Any]] = []
	seen_job_keys: set[str] = set()
	jobs_per_profile: dict[str, dict[str, int]] = {}
	duplicates_skipped = 0
	blacklisted_titles_count = 0
	query_all_jks: dict[str, set[str]] = {}
	run_started_at: str | None = None

	# Load existing data if today's file exists
	if todays_file:
		try:
			existing_data = load_json_safe(todays_file)
			if existing_data:
				if "jobs" in existing_data:
					job_list = existing_data["jobs"]
					seen_job_keys = {
						job["jk"] for job in job_list if isinstance(job.get("jk"), str)
					}
				if "stats" in existing_data:
					jobs_per_profile = existing_data["stats"].get("by_profile", {})
					duplicates_skipped = existing_data["stats"].get(
						"duplicates_skipped", 0
					)
					blacklisted_titles_count = existing_data["stats"].get(
						"blacklisted_titles_removed", 0
					)

				queries_data = existing_data.get("queries", {})
				query_all_jks = {
					q: {jk for jk in jks if isinstance(jk, str)}
					for q, jks in queries_data.items()
				}

				run_started_at = existing_data.get("run_at")

				failed_urls_to_retry = existing_data.get("stats", {}).get(
					"failed_searches", []
				)
				if failed_urls_to_retry:
					# Normalize old format (list of strings) to new format (list of dicts)
					if isinstance(failed_urls_to_retry[0], str):
						failed_urls_to_retry = [
							{"url": u, "query": "unknown", "profile_key": "unknown"}
							for u in failed_urls_to_retry
						]
					retry_mode = True
					logger.info(
						f"Found {len(failed_urls_to_retry)} failed URLs from today's run. Entering retry-only mode."
					)
				else:
					logger.info(
						f"Loaded {len(job_list)} existing jobs from today's file."
					)
		except Exception as e:
			logger.warning(f"Could not load today's JOB_CARDS file: {e}")

	if run_started_at is None:
		run_started_at = get_timestamp()

	# If not retrying, skip already-completed profiles
	if not retry_mode and todays_file and jobs_per_profile:
		pending_indices = [
			i
			for i, p in enumerate(validated_profiles)
			if profile_keys[i] not in jobs_per_profile
		]
		if not pending_indices:
			logger.info("All search profiles already collected today. Nothing to do.")
			return
		validated_profiles = [validated_profiles[i] for i in pending_indices]
		profile_keys = [profile_keys[i] for i in pending_indices]
		logger.info(
			f"{len(pending_indices)} uncollected profile(s) remaining out of "
			f"{len(jobs_per_profile) + len(pending_indices)} total."
		)

	try:
		async with browser_session(INDEED_BASE_URL) as (_, page, is_logged_in):
			all_failed_urls: list[dict[str, str]] = []

			if retry_mode and failed_urls_to_retry:
				# RETRY MODE: Only process failed URLs, skip normal searches
				logger.info("Starting retry-only mode for failed URLs")
				(
					retry_failed_urls,
					retry_new_jobs,
					retry_dupes,
				) = await process_failed_urls(
					page,
					failed_urls_to_retry,
					seen_job_keys,
					job_list,
					jobs_per_profile,
					duplicates_skipped,
					query_all_jks,
					is_logged_in,
				)
				all_failed_urls.extend(retry_failed_urls)
				duplicates_skipped += retry_dupes
				logger.info(
					f"Retry complete: {retry_new_jobs} new jobs added, {retry_dupes} duplicates skipped"
				)

				if BLACKLISTED_TITLE_WORDS:
					before = len(job_list)
					job_list = filter_by_blacklist(
						job_list, BLACKLISTED_TITLE_WORDS, field="title"
					)
					filtered_out = before - len(job_list)
					if filtered_out:
						blacklisted_titles_count += filtered_out
						logger.info("%d jobs filtered out by title", filtered_out)

				if WHITELISTED_JOB_TYPES:
					before = len(job_list)
					job_list = filter_by_field(
						job_list, WHITELISTED_JOB_TYPES, field="job_type"
					)
					filtered_out = before - len(job_list)
					if filtered_out:
						logger.info("%d jobs filtered out by job_type", filtered_out)

			else:
				# NORMAL MODE: Run full search for all profiles
				logger.info("Starting normal search mode")
				for idx, profile in enumerate(validated_profiles):
					profile_key = profile_keys[idx]
					logger.info(
						"Profile %d/%d — %s",
						idx + 1,
						len(validated_profiles),
						profile_key,
					)

					new_jobs, dupes, failed_urls = await run_single_search(
						page,
						profile,
						seen_job_keys,
						job_list,
						jobs_per_profile,
						query_all_jks,
						is_logged_in,
					)
					all_failed_urls.extend(failed_urls)
					duplicates_skipped += dupes
					logger.info("%d new jobs collected", new_jobs)

					if BLACKLISTED_TITLE_WORDS:
						before = len(job_list)
						job_list = filter_by_blacklist(
							job_list, BLACKLISTED_TITLE_WORDS, field="title"
						)
						filtered_out = before - len(job_list)
						if filtered_out:
							blacklisted_titles_count += filtered_out
							logger.info("%d jobs filtered out by title", filtered_out)

					if WHITELISTED_JOB_TYPES:
						before = len(job_list)
						job_list = filter_by_field(
							job_list, WHITELISTED_JOB_TYPES, field="job_type"
						)
						filtered_out = before - len(job_list)
						if filtered_out:
							logger.info(
								"%d jobs filtered out by job_type", filtered_out
							)

					_save_output(
						output_file,
						job_list,
						duplicates_skipped,
						run_started_at,
						blacklisted_titles_count,
						all_failed_urls,
						query_all_jks,
					)

			# Final save after all processing
			_save_output(
				output_file,
				job_list,
				duplicates_skipped,
				run_started_at,
				blacklisted_titles_count,
				all_failed_urls,
				query_all_jks,
			)

			mode_desc = "retry" if retry_mode else "normal"
			logger.info(
				f"{mode_desc.capitalize()} mode complete. {len(job_list)} unique jobs saved to {output_file.name}"
			)

	except ConnectionError:
		logger.critical("Browser connection lost. Aborting search.")
	except Exception as error:
		logger.error("Critical Error: %s", error)


if __name__ == "__main__":
	setup_logging()
	nodriver.loop().run_until_complete(search_ids())
