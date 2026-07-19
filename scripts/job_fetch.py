from typing import Any

import nodriver

from scripts.browser_manager import browser_session
from scripts.browser_utils import ensure_page_cleared, human_sleep
from scripts.config import RETRY_MAX_ATTEMPTS, Sleep
from scripts.logger import get_logger, setup_logging
from scripts.outputs import (
	get_job_id,
	get_latest_aggregate_file,
	get_output_file,
	get_run_timestamp,
	load_aggregate_jobs,
	load_existing_details,
	save_output,
)
from scripts.sites.registry import DEFAULT_SITE, get_site
from scripts.utils import retry_async


logger = get_logger("job_fetch")


async def _scrape_job_attempt(
	page, job_id: str, job_url: str, job: dict[str, Any], site
) -> dict[str, Any]:
	await page.get(job_url)
	await ensure_page_cleared(page)
	await human_sleep(Sleep.SHORT)

	html_eval = await page.evaluate("document.documentElement.outerHTML")
	html_content = html_eval if isinstance(html_eval, str) else ""

	detail_data = site.parse_job_details(html_content) or {}

	meaningful_fields = ["job_description"]
	populated = [k for k in meaningful_fields if detail_data.get(k)]
	empty = [k for k in meaningful_fields if not detail_data.get(k)]
	logger.debug(
		"[%s] Extraction complete — populated: %d fields (%s), empty: %d fields (%s)",
		job_id,
		len(populated),
		populated,
		len(empty),
		empty,
	)

	result = {**job, **detail_data}
	logger.info("[%s] Successfully extracted detail", job_id)
	return result


def _on_failure(job_id: str, attempt: int, error: Exception) -> None:
	logger.warning(
		"[%s] Error on attempt %d/%d: %s",
		job_id,
		attempt + 1,
		RETRY_MAX_ATTEMPTS,
		type(error).__name__,
	)


async def scrape_single_job(page, job: dict[str, Any], site) -> dict[str, Any]:
	job_url_raw = job.get("url")
	job_id = get_job_id(job)

	if not job_id:
		raise ValueError("Job has no id (job_id/jk)")
	job_id = str(job_id)

	if not job_url_raw:
		raise ValueError(f"Job {job_id} has no URL")
	job_url = job_url_raw if isinstance(job_url_raw, str) else str(job_url_raw)

	logger.info("[%s] Scraping job detail...", job_id)
	logger.debug("[%s] Visiting URL: %s", job_id, job_url)

	try:
		return await retry_async(
			_scrape_job_attempt,
			page,
			job_id,
			job_url,
			job,
			site,
			max_attempts=RETRY_MAX_ATTEMPTS,
			on_failure=lambda attempt, error: _on_failure(job_id, attempt, error),
		)
	except Exception as e:
		error_type = type(e).__name__.lower()
		logger.warning("[%s] All %d attempts failed", job_id, RETRY_MAX_ATTEMPTS)
		return {
			"job_id": job_id,
			"url": job_url,
			"scrape_error": error_type,
		}


async def main(site_name: str = DEFAULT_SITE):
	site = get_site(site_name)
	aggregate_file = get_latest_aggregate_file(site_name)
	if not aggregate_file:
		logger.error("No aggregate file found. Run job_search.py first.")
		return

	logger.info("Using aggregate file: %s", aggregate_file.name)

	aggregate_jobs = load_aggregate_jobs(aggregate_file)
	if not aggregate_jobs:
		logger.error("No jobs found in aggregate file")
		return

	logger.info("Found %d jobs in aggregate file", len(aggregate_jobs))

	existing_details = load_existing_details(site_name)
	logger.info("Already have %d jobs in detailed file", len(existing_details))

	output_file = get_output_file(site_name)
	run_started_at = get_run_timestamp()
	logger.info("Output file: %s", output_file.name)

	successful = 0
	skipped = 0
	total_processed = 0

	# ``requires_browser`` drives whether a browser session is opened to scrape
	# the full job description. Indeed needs it (description lives behind
	# ``viewjob?jk=``). Rio Vagas also needs it, but only because its feed
	# description is truncated — the reason is structural, not "fetching".
	needs_browser = site.requires_browser

	try:
		if needs_browser:
			async with browser_session(site.base_url, site_name=site_name) as (_, page, _):
				_, successful, skipped, total_processed = await _process_jobs(
					page, site, aggregate_jobs, existing_details, run_started_at, output_file, aggregate_file
				)
		else:
			_, successful, skipped, total_processed = await _process_jobs(
				None, site, aggregate_jobs, existing_details, run_started_at, output_file, aggregate_file
			)

		logger.info(
			"Complete! %d jobs processed: %d successful, %d skipped",
			total_processed,
			successful,
			skipped,
		)

	except Exception as error:
		logger.error("Critical Error: %s", error)


async def _process_jobs(
	page, site, aggregate_jobs, existing_details, run_started_at, output_file, aggregate_file
) -> tuple[list[dict[str, Any]], int, int, int]:
	job_list: list[dict[str, Any]] = []
	successful = 0
	skipped = 0
	total_processed = 0

	for idx, job in enumerate(aggregate_jobs):
		job_id = get_job_id(job)
		if job_id and job_id in existing_details:
			existing = existing_details[job_id]
			if existing.get("job_description") is not None:
				logger.info("[%s] Already scraped successfully, skipping", job_id)
				job_list.append(existing)
				successful += 1
				total_processed += 1
				continue
			logger.info("[%s] Previous scrape failed, retrying", job_id)

		logger.info("[Job %d/%d] %s", idx + 1, len(aggregate_jobs), job_id)
		# Feed-based sites already carry the description; skip the browser.
		if page is None:
			result = job
		else:
			result = await scrape_single_job(page, job, site)
		job_list.append(result)

		if result.get("job_description") is not None:
			successful += 1
		else:
			skipped += 1
		total_processed += 1

		save_output(
			output_file,
			aggregate_file,
			job_list,
			len(aggregate_jobs),
			run_started_at,
			successful,
			skipped,
		)
		logger.info(
			"[%s] Progress: %d/%d successful, %d skipped",
			job_id,
			successful,
			total_processed,
			skipped,
		)

		if idx < len(aggregate_jobs) - 1 and page is not None:
			await human_sleep(Sleep.MEDIUM)

	return job_list, successful, skipped, total_processed


if __name__ == "__main__":
	setup_logging()
	nodriver.loop().run_until_complete(main())
