"""Indeed implementation of the ``BaseSite`` contract.

This port preserves the existing Indeed behaviour (mosaic JSON extraction,
Google login, ``viewjob?jk=`` URLs) while fitting the shared site abstraction.

Indeed is a *browser-driven, server-filtered* board: the ``query`` profile
field is sent server-side as the ``q=`` URL param, so Indeed returns jobs
already pre-filtered. The client-side work is only extraction and dedup.
"""

import urllib.parse
from typing import Any

from scripts.browser_utils import ensure_page_cleared, human_sleep, wait_for_with_retry
from scripts.config import INDEED_BASE_URL, IndeedURL, Sleep
from scripts.filters import filter_by_blacklist, filter_by_field
from scripts.json_extractor import build_job_url, extract_job_cards
from scripts.logger import get_logger
from scripts.search_profile import profiles_file_for
from scripts.sites.base import BaseSite, SearchFailure


# ─── Indeed-specific configuration (moved out of the shared config.py) ───────
# These constants describe Indeed's site structure only; no other board uses
# them, so they live with the Indeed implementation (AGENTS.md: separation).

# Maximum search pages fetched per profile when authenticated (1 when not).
MAX_PAGES: int = 2

INDEED_LOGIN_URL: str = "https://secure.indeed.com/auth"


class Selector:
	"""CSS selectors used throughout the Indeed application."""

	JOB_LINK = "a[data-jk]"
	NO_RESULTS = ".jobsearch-NoResult-messageContainer"


class AuthSelector:
	"""Selectors for Indeed authentication flows (Google login)."""

	GOOGLE_EMAIL_INPUT = 'input[name="identifier"]'
	GOOGLE_PASSWORD_INPUT = 'input[type="password"]'


class IndeedSelector:
	"""CSS selectors for Indeed job pages."""

	DESCRIPTION_PRIMARY = "#jobDescriptionText"
	DESCRIPTION_SECONDARY = ".jobsearch-BodyContainer"


logger = get_logger("site_indeed")


async def _no_results(page) -> bool:
	"""Return True if the page shows Indeed's empty-results container."""
	return await page.query_selector(Selector.NO_RESULTS) is not None


def _create_job_entry(result: dict[str, Any], query: str, profile_key: str) -> dict[str, Any]:
	"""Build a job entry dict from an Indeed mosaic job card result."""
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
		"profile_key": profile_key,
	}


class IndeedSite(BaseSite):
	"""Indeed.com.br job board integration."""

	name = "indeed"

	def __init__(self) -> None:
		# Set by the orchestrator from the browser session before ``search``,
		# since Indeed allows more result pages when authenticated.
		self._is_logged_in: bool = False

	@property
	def requires_browser(self) -> bool:
		return True

	@property
	def auth_strategy(self):
		from scripts.auth import login_to_indeed

		return login_to_indeed

	@property
	def base_url(self) -> str:
		return INDEED_BASE_URL

	@property
	def job_id_field(self) -> str:
		return "jk"

	@property
	def fetches_details(self) -> bool:
		return True

	@property
	def applies_post_filters(self) -> bool:
		# Indeed's payload carries a ``job_type`` field and the operator tunes
		# title blacklisting / job-type whitelisting in its own profile file,
		# so it owns a post-search filtering pass.
		return True

	@staticmethod
	def _load_filter_config() -> dict[str, Any]:
		"""Read Indeed's owned filter rules from its profile file."""
		import json

		profile_file = profiles_file_for("indeed")
		if not profile_file.exists():
			return {}
		with profile_file.open(encoding="utf-8") as f:
			raw = json.load(f)
		if isinstance(raw, dict):
			defaults = raw.get("_defaults", {})
		else:
			defaults = next(
				(e for e in raw if isinstance(e, dict) and "_defaults" in e), {}
			).get("_defaults", {})
		return {
			"whitelisted_job_types": defaults.get("whitelisted_job_types", []),
			"blacklisted_title_words": defaults.get("blacklisted_title_words", []),
		}

	def apply_post_filters(
		self,
		job_list: list[dict[str, Any]],
	) -> tuple[list[dict[str, Any]], int, int]:
		"""Apply Indeed's owned post-search filters.

		Returns ``(filtered_jobs, titles_removed, job_types_removed)``.
		Rules live in ``input/search_profiles_indeed.json`` (under ``_defaults``)
		so they stay scoped to Indeed and never bleed into other boards.
		"""
		config = self._load_filter_config()
		blacklisted = 0
		whitelisted = 0

		title_words = config.get("blacklisted_title_words") or []
		if title_words:
			before = len(job_list)
			job_list = filter_by_blacklist(job_list, title_words, field="title")
			blacklisted = before - len(job_list)

		job_types = config.get("whitelisted_job_types") or []
		if job_types:
			before = len(job_list)
			job_list = filter_by_field(job_list, job_types, field="job_type")
			whitelisted = before - len(job_list)

		return job_list, blacklisted, whitelisted

	def build_job_url(self, job_id: str) -> str:
		return build_job_url(job_id)

	def parse_job_details(self, html: str) -> dict[str, Any] | None:
		from scripts.json_extractor import extract_job_details

		return extract_job_details(html)

	async def search(
		self,
		page,
		profiles: list[dict[str, Any]],
		seen_job_keys: set[str],
		job_list: list[dict[str, Any]],
		jobs_per_profile: dict[str, dict[str, int]],
		query_all_keys: dict[str, set[str]],
	) -> list[SearchFailure]:
		from scripts.job_search import build_search_params
		from scripts.search_profile import build_profile_key

		all_failed: list[SearchFailure] = []

		for profile in profiles:
			profile_key = build_profile_key("indeed", profile)
			max_pages = MAX_PAGES if self._is_logged_in else 1
			results_per_page = profile.get("results_per_page", 15)
			new_jobs = 0
			duplicates = 0

			for current_page in range(max_pages):
				params = build_search_params(profile, current_page)
				search_url = (
					f"{INDEED_BASE_URL}/{IndeedURL.JOBS_SEARCH_PATH}"
					f"{urllib.parse.urlencode(params)}"
				)
				try:
					logger.info("Page %d — %s", current_page + 1, profile_key)
					await page.get(search_url)
					await ensure_page_cleared(page)

					if current_page == 0 and await _no_results(page):
						logger.warning("No jobs found (0 results)")
						await human_sleep(Sleep.MEDIUM)
						break

					element = await wait_for_with_retry(page, Selector.JOB_LINK)
					if element is None:
						logger.warning("Page %d — no job links", current_page + 1)
						all_failed.append(SearchFailure(
							kind="url", site=self.name, url=search_url,
							profile_key=profile_key, query=profile["query"],
						))
						await human_sleep(Sleep.MEDIUM)
						continue

					html = await page.evaluate("document.documentElement.outerHTML")
					job_results = extract_job_cards(html)
					if not job_results:
						logger.warning("Page %d — no job data", current_page + 1)
						all_failed.append(SearchFailure(
							kind="url", site=self.name, url=search_url,
							profile_key=profile_key, query=profile["query"],
						))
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
							continue
						query_all_keys.setdefault(profile["query"], set()).add(jk)
						if jk in seen_job_keys:
							duplicates += 1
							continue
						seen_job_keys.add(jk)
						job_list.append(_create_job_entry(result, profile["query"], profile_key))
						page_new += 1
						new_jobs += 1

					logger.info("%d new jobs. Total unique: %d", page_new, len(job_list))

					if page_new < results_per_page:
						logger.info("Last page reached")
						await human_sleep(Sleep.MEDIUM)
						break

				except Exception as error:
					if isinstance(error, ConnectionError):
						raise
					logger.error("Page %d failed: %s", current_page + 1, error)
					all_failed.append(SearchFailure(
						kind="url", site=self.name, url=search_url,
						profile_key=profile_key, query=profile["query"],
					))
					continue

			jobs_per_profile[profile_key] = {"new": new_jobs, "skipped": duplicates}

		return all_failed

	async def retry_failed_urls(
		self,
		page,
		failed_entries: list[SearchFailure],
		seen_job_keys: set[str],
		job_list: list[dict[str, Any]],
		query_all_keys: dict[str, set[str]],
	) -> tuple[list[SearchFailure], int, int]:
		"""Retry previously failed Indeed URLs. Returns (failed, new, duplicates)."""
		still_failed: list[SearchFailure] = []
		new_jobs = 0
		duplicates = 0

		for entry in failed_entries:
			search_url = entry.url
			query = entry.query or (entry.profile_key or "unknown").split(" (")[0]
			profile_key = entry.profile_key or "unknown"
			try:
				logger.info("Retrying failed URL: %s", search_url)
				await page.get(search_url)
				await ensure_page_cleared(page)

				if await _no_results(page):
					logger.warning("No jobs found (0 results)")
					await human_sleep(Sleep.MEDIUM)
					continue

				element = await wait_for_with_retry(page, Selector.JOB_LINK)
				if element is None:
					logger.warning("No job links found after retries")
					still_failed.append(entry)
					await human_sleep(Sleep.MEDIUM)
					continue

				html = await page.evaluate("document.documentElement.outerHTML")
				job_results = extract_job_cards(html)
				if not job_results:
					logger.warning("No job data found in page")
					still_failed.append(entry)
					continue

				page_new = 0
				for result in job_results:
					jk = result.get("jobkey")
					if not jk:
						continue
					query_all_keys.setdefault(query, set()).add(jk)
					if jk in seen_job_keys:
						duplicates += 1
						continue
					seen_job_keys.add(jk)
					job_list.append(_create_job_entry(result, query, profile_key))
					page_new += 1
					new_jobs += 1

				logger.info("%d new jobs from retry. Total unique: %d", page_new, len(job_list))
			except Exception as error:
				if isinstance(error, ConnectionError):
					raise
				logger.error("Retry failed: %s - %s", search_url, error)
				still_failed.append(entry)
				continue

		return still_failed, new_jobs, duplicates
