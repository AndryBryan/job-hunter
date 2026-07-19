"""Shared output utilities for job-hunter."""

import json
from datetime import datetime
from pathlib import Path
from typing import Any


def get_output_dir() -> Path:
	"""Get the output directory path, creating it if needed."""
	output_dir = Path(__file__).parent.parent / "output"
	output_dir.mkdir(parents=True, exist_ok=True)
	return output_dir


def write_json(file_path: Path, data: dict[str, Any]) -> None:
	"""Write data to a JSON file with pretty formatting."""
	with file_path.open("w", encoding="utf-8") as f:
		json.dump(data, f, indent=4, ensure_ascii=False)


def read_json(file_path: Path) -> dict[str, Any]:
	"""Read and parse a JSON file."""
	with file_path.open(encoding="utf-8") as f:
		return json.load(f)


def load_json_safe(file_path: Path) -> dict[str, Any] | None:
	"""Load JSON file, returning None if it doesn't exist or is invalid."""
	if not file_path.exists():
		return None
	try:
		return read_json(file_path)
	except (json.JSONDecodeError, OSError):
		return None


def get_date_string() -> str:
	"""Get current date formatted for filenames."""
	return datetime.now().strftime("%d-%m-%Y")


def get_run_timestamp() -> str:
	"""Full local timestamp for the ``run_at`` output field (date + time + offset).

	Keeps the ``DD-MM-YYYY`` prefix so existing ``run_at[:10]`` date parsing
	(report.py) keeps working; appends local HH:MM:SS and the zone offset.
	"""
	return datetime.now().astimezone().strftime("%d-%m-%Y %H:%M:%S %z")


def get_latest_aggregate_file(site: str = "") -> Path | None:
	"""Get the most recent aggregate file for a site (empty = any)."""
	output_dir = get_output_dir()
	if not output_dir.exists():
		return None
	pattern = f"JOB_CARDS_{site}_*.json" if site else "JOB_CARDS_*.json"
	files = sorted(output_dir.glob(pattern), reverse=True)
	return files[0] if files else None


def get_latest_description_file(site: str = "") -> Path | None:
	"""Get the most recent job description file for a site (empty = any)."""
	output_dir = get_output_dir()
	if not output_dir.exists():
		return None
	pattern = f"JOB_DESCRIPTION_{site}_*.json" if site else "JOB_DESCRIPTION_*.json"
	files = sorted(output_dir.glob(pattern), reverse=True)
	return files[0] if files else None


def get_evaluation_output_file(site: str = "") -> Path:
	"""Get the output JSON file path for rated jobs of a site."""
	output_dir = get_output_dir()
	return output_dir / f"JOB_EVALUATION_{site}_{get_date_string()}.json"


def get_latest_evaluation_file(site: str = "") -> Path | None:
	"""Get the most recent evaluation JSON file for a site (empty = any)."""
	output_dir = get_output_dir()
	if not output_dir.exists():
		return None
	pattern = f"JOB_EVALUATION_{site}_*.json" if site else "JOB_EVALUATION_*.json"
	files = sorted(output_dir.glob(pattern), reverse=True)
	return files[0] if files else None


def get_job_id(job: dict[str, Any]) -> str | None:
	"""Return the stable job id from a job entry (site-agnostic)."""
	job_id = job.get("job_id")
	if isinstance(job_id, str) and job_id.strip():
		return job_id.strip()
	jk = job.get("jk")
	if isinstance(jk, str) and jk.strip():
		return jk.strip()
	return None


def load_existing_details(site: str = "") -> dict[str, dict[str, Any]]:
	"""Load existing job details from the output file, keyed by job id."""
	output_file = get_output_file(site)
	data = load_json_safe(output_file)
	if not data:
		return {}
	jobs = data.get("jobs", [])
	return {
		job_id: job
		for job in jobs
		if (job_id := get_job_id(job)) is not None
	}


def get_output_file(site: str = "") -> Path:
	"""Get the output file path for detailed job data of a site."""
	output_dir = get_output_dir()
	return output_dir / f"JOB_DESCRIPTION_{site}_{get_date_string()}.json"


def get_search_output_file(site: str = "") -> Path:
	"""Get the output file path for searched job cards of a site."""
	output_dir = get_output_dir()
	return output_dir / f"JOB_CARDS_{site}_{get_date_string()}.json"


def get_raw_feed_file(date_str: str | None = None) -> Path:
	"""Get the output file path for the raw, unfiltered Rio Vagas feed.

	The feed is downloaded page-by-page and persisted here as-is (one file per
	run-date) before the client-side keyword filter is applied.
	"""
	output_dir = get_output_dir()
	if date_str is None:
		date_str = get_date_string()
	return output_dir / f"riovagas_feed_{date_str}.json"


def get_discarded_feed_file(date_str: str | None = None) -> Path:
	"""Get the output file path for Rio Vagas postings discarded by Stage 2.

	Mirrors :func:`get_raw_feed_file` (same date-scoping): every job the keyword
	filter drops (no positive match, or a negative-keyword hit) is persisted
	here with a ``discard_reason`` and the keywords that caused it, so rejected
	postings are auditable instead of silently lost.
	"""
	output_dir = get_output_dir()
	if date_str is None:
		date_str = get_date_string()
	return output_dir / f"riovagas_discarded_{date_str}.json"


def load_aggregate_jobs(aggregate_file: Path) -> list[dict[str, Any]]:
	"""Load jobs from an aggregate file."""
	data = load_json_safe(aggregate_file)
	return data.get("jobs", []) if data else []


def save_output(
	output_file: Path,
	aggregate_file: Path,
	job_list: list[dict[str, Any]],
	total_jobs: int,
	run_started_at: str,
	successful: int,
	skipped: int,
) -> None:
	"""Save job detail scraping results to file."""
	output_data = build_fetch_output(
		run_started_at,
		aggregate_file.name,
		total_jobs,
		successful,
		skipped,
		job_list,
	)
	write_json(output_file, output_data)


def build_search_output(
	run_started_at: str,
	job_list: list[dict[str, Any]],
	duplicates_skipped: int,
	blacklisted_titles_removed: int = 0,
	whitelisted_job_types_removed: int = 0,
	failed_searches: list[dict[str, str]] | None = None,
	query_all_jks: dict[str, set[str]] | None = None,
	jobs_per_profile: dict[str, dict[str, int]] | None = None,
	meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
	"""Build the output structure for job search results."""
	stats: dict[str, Any] = {
		"total_unique_jobs": len(job_list),
		"duplicates_skipped": duplicates_skipped,
	}
	if blacklisted_titles_removed:
		stats["blacklisted_titles_removed"] = blacklisted_titles_removed
	if whitelisted_job_types_removed:
		stats["whitelisted_job_types_removed"] = whitelisted_job_types_removed
	if failed_searches:
		stats["failed_searches"] = failed_searches
	if jobs_per_profile:
		stats["by_profile"] = jobs_per_profile

	# Map each job id to its canonical detail URL (already present on every job
	# entry under "url") so the term -> jobs listing reports URLs, not raw ids.
	job_url_by_id: dict[str, str] = {}
	for job in job_list:
		job_id = job.get("job_id") or job.get("jk")
		job_url = job.get("url")
		if job_id and job_url:
			job_url_by_id[job_id] = job_url

	matched_terms: dict[str, list[str]] = {
		term: sorted(job_url_by_id.get(jk, jk) for jk in jks)
		for term, jks in (query_all_jks or {}).items()
	}

	output: dict[str, Any] = {
		"run_at": run_started_at,
		"stats": stats,
		"jobs": job_list,
		"matched_terms": matched_terms,
	}
	if meta:
		output["meta"] = meta
	return output


def build_fetch_output(
	run_started_at: str,
	aggregate_file_name: str,
	total_jobs: int,
	successful: int,
	skipped: int,
	job_list: list[dict[str, Any]],
) -> dict[str, Any]:
	"""Build the output structure for job detail scraping results."""
	return {
		"run_at": run_started_at,
		"input_file": aggregate_file_name,
		"total_jobs": total_jobs,
		"successful": successful,
		"skipped": skipped,
		"jobs": job_list,
	}
