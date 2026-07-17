from typing import Any

import nodriver

from scripts.browser_manager import browser_session
from scripts.browser_utils import ensure_page_cleared, human_sleep
from scripts.config import INDEED_BASE_URL, RETRY_MAX_ATTEMPTS, Sleep
from scripts.json_extractor import extract_job_details
from scripts.logger import get_logger, setup_logging
from scripts.outputs import (
	get_date_string,
	get_latest_aggregate_file,
	get_output_file,
	load_aggregate_jobs,
	load_existing_details,
	save_output,
)
from scripts.utils import retry_async


logger = get_logger("job_fetch")


async def _scrape_job_attempt(
	page, jk: str, job_url: str, job: dict[str, Any]
) -> dict[str, Any]:
	await page.get(job_url)

	await ensure_page_cleared(page)

	await human_sleep(Sleep.SHORT)

	html_eval = await page.evaluate("document.documentElement.outerHTML")
	html_content = html_eval if isinstance(html_eval, str) else ""

	detail_data = extract_job_details(html_content)

	# Only check meaningful field that uniquely comes from detail extraction
	meaningful_fields = ["job_description"]
	populated = [k for k in meaningful_fields if detail_data.get(k)]
	empty = [k for k in meaningful_fields if not detail_data.get(k)]
	logger.debug(
		"[%s] Extraction complete — populated: %d fields (%s), empty: %d fields (%s)",
		jk,
		len(populated),
		populated,
		len(empty),
		empty,
	)

	result = {**job, **detail_data}

	logger.info("[%s] Successfully extracted detail", jk)
	return result


def _on_failure(jk: str, attempt: int, error: Exception) -> None:
	logger.warning(
		"[%s] Error on attempt %d/%d: %s",
		jk,
		attempt + 1,
		RETRY_MAX_ATTEMPTS,
		type(error).__name__,
	)


async def scrape_single_job(page, job: dict[str, Any]) -> dict[str, Any]:
	job_url_raw = job.get("url")
	jk_raw = job.get("jk")

	if not jk_raw:
		raise ValueError("Job has no jk (job key)")
	jk: str = jk_raw if isinstance(jk_raw, str) else str(jk_raw)

	if not job_url_raw:
		raise ValueError(f"Job {jk} has no URL")
	job_url = job_url_raw if isinstance(job_url_raw, str) else str(job_url_raw)

	logger.info("[%s] Scraping job detail...", jk)
	logger.debug("[%s] Visiting URL: %s", jk, job_url)

	try:
		return await retry_async(
			_scrape_job_attempt,
			page,
			jk,
			job_url,
			job,
			max_attempts=RETRY_MAX_ATTEMPTS,
			on_failure=lambda attempt, error: _on_failure(jk, attempt, error),
		)
	except Exception as e:
		error_type = type(e).__name__.lower()
		logger.warning("[%s] All %d attempts failed", jk, RETRY_MAX_ATTEMPTS)
		return {
			"jk": jk,
			"url": job_url,
			"scrape_error": error_type,
		}


async def main():
	aggregate_file = get_latest_aggregate_file()
	if not aggregate_file:
		logger.error("No aggregate file found. Run job_search.py first.")
		return

	logger.info("Using aggregate file: %s", aggregate_file.name)

	aggregate_jobs = load_aggregate_jobs(aggregate_file)
	if not aggregate_jobs:
		logger.error("No jobs found in aggregate file")
		return

	logger.info("Found %d jobs in aggregate file", len(aggregate_jobs))

	existing_details = load_existing_details()
	logger.info("Already have %d jobs in detailed file", len(existing_details))

	output_file = get_output_file()
	run_started_at = get_date_string()
	logger.info("Output file: %s", output_file.name)

	job_list: list[dict[str, Any]] = []
	successful = 0
	skipped = 0
	total_processed = 0

	try:
		async with browser_session(INDEED_BASE_URL) as (_, page, _):
			for idx, job in enumerate(aggregate_jobs):
				jk = job.get("jk")

				if jk in existing_details:
					existing = existing_details[jk]
					if existing.get("job_description") is not None:
						logger.info("[%s] Already scraped successfully, skipping", jk)
						job_list.append(existing)
						successful += 1
						total_processed += 1
						continue
					logger.info("[%s] Previous scrape failed, retrying", jk)

				logger.info("[Job %d/%d] %s", idx + 1, len(aggregate_jobs), jk)
				result = await scrape_single_job(page, job)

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
				logger.debug(
					"[%s] Output saved — total processed: %d",
					jk,
					total_processed,
				)
				logger.info(
					"[%s] Progress: %d/%d successful, %d skipped",
					jk,
					successful,
					total_processed,
					skipped,
				)

				if idx < len(aggregate_jobs) - 1:
					await human_sleep(Sleep.MEDIUM)

			logger.info(
				"Complete! %d jobs processed: %d successful, %d skipped",
				total_processed,
				successful,
				skipped,
			)

	except Exception as error:
		logger.error("Critical Error: %s", error)


if __name__ == "__main__":
	setup_logging()
	nodriver.loop().run_until_complete(main())
