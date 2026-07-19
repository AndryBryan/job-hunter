"""Job search orchestration for job-hunter.

Site-agnostic: loads the profiles for the active site, delegates board-specific
search to the site instance, and handles deduplication, resume, output and
post-search filtering shared across all sites.
"""

from pathlib import Path
from typing import Any

import nodriver

from scripts.browser_manager import browser_session
from scripts.logger import get_logger, setup_logging
from scripts.outputs import (
	build_search_output,
	get_run_timestamp,
	get_search_output_file,
	load_json_safe,
	write_json,
)
from scripts.search_profile import load_profiles_for_site, profiles_file_for
from scripts.sites.base import SearchFailure
from scripts.sites.registry import DEFAULT_SITE, get_site


logger = get_logger("job_search")


def get_todays_job_cards_file(site_name: str = "") -> Path | None:
	"""Get today's JOB_CARDS file for a site if it exists."""
	output_file = get_search_output_file(site_name)
	return output_file if output_file.exists() else None


def build_search_params(
	search_profile: dict[str, Any], page_number: int
) -> dict[str, Any]:
	"""Build Indeed query-string params from a validated Indeed profile."""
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


def _save_output(
	output_file: Path,
	job_list: list[dict[str, Any]],
	duplicates_skipped: int,
	run_started_at: str,
	blacklisted_titles_removed: int = 0,
	whitelisted_job_types_removed: int = 0,
	failed_searches: list[dict[str, str]] | None = None,
	query_all_keys: dict[str, set[str]] | None = None,
	jobs_per_profile: dict[str, dict[str, int]] | None = None,
	meta: dict[str, Any] | None = None,
) -> None:
	output = build_search_output(
		run_started_at,
		job_list,
		duplicates_skipped,
		blacklisted_titles_removed,
		whitelisted_job_types_removed,
		failed_searches,
		query_all_keys,
		jobs_per_profile,
		meta,
	)
	write_json(output_file, output)


def _apply_post_filters(
	job_list: list[dict[str, Any]], site
) -> tuple[list[dict[str, Any]], int, int]:
	"""Delegate post-search filtering to the active site when it owns one.

	Each site declares whether it applies its own post-search filters via
	``site.applies_post_filters``; Rio Vagas, for example, already filters its
	feed during collection and opts out. Indeed keeps a ``job_type`` whitelist
	and a title blacklist defined in its own profile file and opts in.
	Returns ``(jobs, blacklisted_titles, whitelisted_job_types)``.
	"""
	if not site.applies_post_filters:
		return job_list, 0, 0
	return site.apply_post_filters(job_list)


async def _run_search(site_name: str = DEFAULT_SITE) -> None:
	site = get_site(site_name)

	profiles_file = profiles_file_for(site_name)
	if not profiles_file.exists():
		raise FileNotFoundError(
			f"Profile file not found at {profiles_file}. "
			"Create it with your search profiles."
		)

	validated_profiles = load_profiles_for_site(site_name, profiles_file)
	profile_keys = [p["_profile_key"] for p in validated_profiles]

	output_file = get_search_output_file(site_name)

	todays_file = get_todays_job_cards_file(site_name)
	retry_mode = False
	failed_urls_to_retry: list[dict[str, Any]] = []

	job_list: list[dict[str, Any]] = []
	seen_job_keys: set[str] = set()
	jobs_per_profile: dict[str, dict[str, int]] = {}
	duplicates_skipped = 0
	blacklisted_titles_count = 0
	whitelisted_job_types_count = 0
	query_all_keys: dict[str, set[str]] = {}
	run_started_at: str | None = None
	job_id_field = site.job_id_field

	if todays_file:
		try:
			existing_data = load_json_safe(todays_file)
			if existing_data:
				if "jobs" in existing_data:
					job_list = existing_data["jobs"]
				seen_job_keys = {
					job_id
					for job in job_list
					if isinstance(job_id := job.get(job_id_field), str)
				}
				if "stats" in existing_data:
					jobs_per_profile = existing_data["stats"].get("by_profile", {})
					duplicates_skipped = existing_data["stats"].get(
						"duplicates_skipped", 0
					)
					blacklisted_titles_count = existing_data["stats"].get(
					"blacklisted_titles_removed", 0
				)
				run_started_at = existing_data.get("run_at")
				failed_urls_to_retry = existing_data.get("stats", {}).get(
					"failed_searches", []
				)
				if failed_urls_to_retry:
					retry_mode = True
					logger.info(
						"Found %d failed URLs. Entering retry-only mode.",
						len(failed_urls_to_retry),
					)
				else:
					logger.info(
						"Loaded %d existing jobs from today's file.", len(job_list)
					)
		except Exception as e:
			logger.warning("Could not load today's JOB_CARDS file: %s", e)

	if run_started_at is None:
		run_started_at = get_run_timestamp()

	if not retry_mode and todays_file and jobs_per_profile and site.requires_browser:
		# Browser sites (Indeed) have one entry per search profile; skip the
		# run once every profile is already collected today. Feed-based sites
		# (Rio Vagas) use a single global filter driven by the feed cursor, not
		# per-profile completion, so this short-circuit does not apply to them.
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
			"%d uncollected profile(s) remaining out of %d total.",
			len(pending_indices),
			len(jobs_per_profile) + len(pending_indices),
		)

	all_failed: list[SearchFailure] = []
	jobs_before = len(job_list)

	if retry_mode and failed_urls_to_retry:
		# ``failed_urls_to_retry`` is loaded from JSON as plain dicts; rebuild
		# typed SearchFailure descriptors so each site routes them correctly.
		pending_failures = [
			SearchFailure(
				kind=entry["kind"],
				site=entry["site"],
				url=entry.get("url"),
				profile_key=entry.get("profile_key"),
				query=entry.get("query"),
				page=entry.get("page"),
			)
			for entry in failed_urls_to_retry
		]
		if site.requires_browser:
			async with browser_session(site.base_url) as (_, page, is_logged_in):
				site._is_logged_in = is_logged_in
				retry_failed, retry_new, retry_dupes = await site.retry_failed_urls(
					page, pending_failures, seen_job_keys, job_list, query_all_keys
				)
				all_failed.extend(retry_failed)
				duplicates_skipped += retry_dupes
				logger.info(
					"Retry complete: %d new jobs, %d duplicates", retry_new, retry_dupes
				)
		else:
			# Feed-based sites (Rio Vagas) retry the feed directly, no browser.
			retry_failed, retry_new, retry_dupes = await site.retry_failed_urls(
				None, pending_failures, seen_job_keys, job_list, query_all_keys
			)
			all_failed.extend(retry_failed)
			duplicates_skipped += retry_dupes
			logger.info(
				"Retry complete: %d new jobs, %d duplicates", retry_new, retry_dupes
			)
	else:
		if site.requires_browser:
			async with browser_session(site.base_url, site_name=site_name) as (
				_,
				page,
				is_logged_in,
			):
				site._is_logged_in = is_logged_in
				all_failed.extend(
					await site.search(
						page,
						validated_profiles,
						seen_job_keys,
						job_list,
						jobs_per_profile,
						query_all_keys,
					)
				)
		else:
			# Public, feed-based site: no browser needed.
			all_failed.extend(
				await site.search(
					None,
					validated_profiles,
					seen_job_keys,
					job_list,
					jobs_per_profile,
					query_all_keys,
				)
			)

	# Serialize typed failures back to plain dicts for JSON output.
	all_failed_urls = [vars(f) for f in all_failed]

	# Jobs collected this run (before post-filters, which only remove).
	new_jobs_this_run = len(job_list) - jobs_before

	job_list, filtered_black, filtered_white = _apply_post_filters(job_list, site)
	blacklisted_titles_count += filtered_black
	whitelisted_job_types_count = filtered_white
	if filtered_white:
		logger.info("%d jobs filtered out by job_type", filtered_white)
	if filtered_black:
		logger.info("%d jobs filtered out by title", filtered_black)

	_save_output(
		output_file,
		job_list,
		duplicates_skipped,
		run_started_at,
		blacklisted_titles_count,
		whitelisted_job_types_count,
		all_failed_urls,
		query_all_keys,
		jobs_per_profile,
		site.last_run_meta,
	)

	mode_desc = "retry" if retry_mode else "normal"
	logger.info(
		"%s complete: %d new job(s), %d total written to %s",
		mode_desc.capitalize(),
		new_jobs_this_run,
		len(job_list),
		output_file.name,
	)


async def search_ids(site_name: str = DEFAULT_SITE) -> None:
	"""Entry point used by the CLI."""
	await _run_search(site_name)


if __name__ == "__main__":
	setup_logging()
	nodriver.loop().run_until_complete(search_ids())
