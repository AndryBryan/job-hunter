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


def get_latest_aggregate_file() -> Path | None:
	"""Get the most recent aggregate file."""
	output_dir = get_output_dir()
	if not output_dir.exists():
		return None
	files = sorted(output_dir.glob("JOB_CARDS_*.json"), reverse=True)
	return files[0] if files else None


def get_latest_description_file() -> Path | None:
	"""Get the most recent job description file."""
	output_dir = get_output_dir()
	if not output_dir.exists():
		return None
	files = sorted(output_dir.glob("JOB_DESCRIPTION_*.json"), reverse=True)
	return files[0] if files else None


def get_evaluation_output_file() -> Path:
	"""Get the output JSON file path for rated jobs."""
	output_dir = get_output_dir()
	return output_dir / f"JOB_EVALUATION_{get_date_string()}.json"


def get_latest_evaluation_file() -> Path | None:
	"""Get the most recent evaluation JSON file."""
	output_dir = get_output_dir()
	if not output_dir.exists():
		return None
	files = sorted(output_dir.glob("JOB_EVALUATION_*.json"), reverse=True)
	return files[0] if files else None


def load_existing_details() -> dict[str, dict[str, Any]]:
	"""Load existing job details from the output file."""
	output_file = get_output_file()
	data = load_json_safe(output_file)
	if not data:
		return {}
	jobs = data.get("jobs", [])
	return {job["jk"]: job for job in jobs if "jk" in job}


def get_output_file() -> Path:
	"""Get the output file path for detailed job data."""
	output_dir = get_output_dir()
	return output_dir / f"JOB_DESCRIPTION_{get_date_string()}.json"


def get_search_output_file() -> Path:
	"""Get the output file path for searched job cards."""
	output_dir = get_output_dir()
	return output_dir / f"JOB_CARDS_{get_date_string()}.json"


def load_aggregate_jobs(aggregate_file: Path) -> list[dict[str, Any]]:
	"""Load jobs from an aggregate file."""
	data = read_json(aggregate_file)
	return data.get("jobs", [])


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


def get_timestamp() -> str:
	"""Get current datetime formatted for JSON timestamps."""
	return datetime.now().strftime("%d-%m-%Y")


def build_search_output(
	run_started_at: str,
	job_list: list[dict[str, Any]],
	duplicates_skipped: int,
	blacklisted_titles_removed: int = 0,
	failed_searches: list[dict[str, str]] | None = None,
	query_all_jks: dict[str, set[str]] | None = None,
) -> dict[str, Any]:
	"""Build the output structure for job search results."""
	stats: dict[str, Any] = {
		"total_unique_jobs": len(job_list),
		"duplicates_skipped": duplicates_skipped,
	}
	if blacklisted_titles_removed:
		stats["blacklisted_titles_removed"] = blacklisted_titles_removed
	if failed_searches:
		stats["failed_searches"] = failed_searches

	queries: dict[str, list[str]] = {
		query: sorted(jks) for query, jks in (query_all_jks or {}).items()
	}

	cleaned_jobs = []
	for job in job_list:
		cleaned = {k: v for k, v in job.items() if k not in ("job_type", "remote")}
		cleaned_jobs.append(cleaned)

	return {
		"run_at": run_started_at,
		"stats": stats,
		"jobs": cleaned_jobs,
		"queries": queries,
	}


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
