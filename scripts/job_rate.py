import asyncio
from pathlib import Path

import nodriver

from scripts.config import LLM_MODEL, RESUME_FILE
from scripts.llm_client import rate
from scripts.logger import get_logger, setup_logging
from scripts.outputs import (
	get_evaluation_output_file,
	get_job_id,
	get_latest_description_file,
	get_run_timestamp,
	load_json_safe,
	write_json,
)
from scripts.sites.registry import DEFAULT_SITE


logger = get_logger("rate_jobs")


RESUME_ENCODING = "utf-8"


def load_resume(resume_path: Path) -> str:
	"""Read and return the resume text content."""
	if not resume_path.exists():
		raise FileNotFoundError(
			f"Resume file not found at {resume_path.name}. "
			"Create it with your resume content."
		)
	return resume_path.read_text(encoding=RESUME_ENCODING)


def load_jobs(input_file: Path) -> list[dict]:
	"""Load jobs from a description file, extracting already-rated ones."""
	data = load_json_safe(input_file)
	if not data:
		raise ValueError(f"Could not load jobs from {input_file}")
	jobs = data.get("jobs", [])
	if not jobs:
		raise ValueError("No jobs found in input file")
	return jobs


def build_output(
	run_started_at: str,
	resume_file: str,
	input_file: Path,
	model: str,
	jobs: list[dict],
	total: int,
	skipped: int,
) -> dict:
	return {
		"run_at": run_started_at,
		"resume_file": resume_file,
		"input_file": input_file.name,
		"model": model,
		"total": total,
		"skipped": skipped,
		"results": jobs,
	}


async def main(site_name: str = DEFAULT_SITE) -> None:
	resume_path = RESUME_FILE
	resume_text = load_resume(resume_path)
	logger.info("Resume loaded from %s", resume_path.name)

	input_file = get_latest_description_file(site_name)
	if not input_file:
		logger.error("No description file found. Run job_fetch.py first.")
		return

	logger.info("Using input file: %s", input_file.name)

	jobs = load_jobs(input_file)
	logger.info("Found %d jobs to rate", len(jobs))

	run_started_at = get_run_timestamp()
	output_file = get_evaluation_output_file(site_name)
	logger.info("Output file: %s", output_file.name)

	flush_interval = 5

	result_list: list[dict] = []
	total = len(jobs)
	completed = 0
	skipped = 0

	existing_eval = load_json_safe(output_file)
	if existing_eval is not None and existing_eval.get("input_file") == input_file.name:
		evaluated_by_id = {
			get_job_id(r): r["evaluation"]
			for r in existing_eval.get("results", [])
			if get_job_id(r) and r.get("evaluation") is not None
		}
		recovered = 0
		for job in jobs:
			job_id = get_job_id(job)
			if job_id in evaluated_by_id:
				job["evaluation"] = evaluated_by_id[job_id]
				result_list.append(job)
				recovered += 1
		completed = 0
		skipped = existing_eval.get("skipped", 0)
		logger.info(
			"Recovered %d already-rated jobs from %s",
			recovered,
			output_file.name,
		)

	try:
		for idx, job in enumerate(jobs):
			title = job.get("title", "?")
			existing_evaluation = job.get("evaluation")

			if existing_evaluation is not None:
				logger.debug("[%s] Already rated, skipping", title)
				continue

			logger.info("[Job %d/%d] %s", idx + 1, total, title)

			job_description = job.get("job_description") or ""
			location = job.get("location")
			remote = job.get("remote")

			try:
				evaluation = await asyncio.to_thread(
					rate,
					resume_text,
					title,
					location,
					remote,
					job_description,
					LLM_MODEL,
				)
			except Exception as e:
				logger.error("[%s] evaluation failed: %s", title, e)
				result = {**job, "evaluation": None}
				result_list.append(result)
				skipped += 1
				continue

			logger.debug("[%s] %s", title, evaluation)

			result = {**job, "evaluation": evaluation}
			result_list.append(result)
			completed += 1

			if completed % flush_interval == 0:
				output_data = build_output(
					run_started_at,
					resume_path.name,
					input_file,
					LLM_MODEL,
					result_list,
					total,
					skipped,
				)
				write_json(output_file, output_data)

		if completed > 0 and completed % flush_interval != 0:
			output_data = build_output(
				run_started_at,
				resume_path.name,
				input_file,
				LLM_MODEL,
				result_list,
				total,
				skipped,
			)
			write_json(output_file, output_data)

		logger.info(
			"Done. %d/%d jobs rated. Saved to %s",
			len(result_list),
			total,
			output_file.name,
		)

	except Exception as error:
		logger.error("Critical error: %s", error)


if __name__ == "__main__":
	setup_logging()
	nodriver.loop().run_until_complete(main())
