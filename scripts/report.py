"""Generate Markdown evaluation reports from evaluation JSON files."""

from datetime import datetime
from pathlib import Path

from scripts.logger import get_logger, setup_logging
from scripts.outputs import (
	get_date_string,
	get_latest_evaluation_file,
	get_output_dir,
	load_json_safe,
)


logger = get_logger("report")


def get_evaluation_markdown_file() -> Path:
	"""Get the output Markdown file path for the evaluation report."""
	output_dir = get_output_dir()
	return output_dir / f"JOB_REPORT_{get_date_string()}.md"


def write_markdown_report(output_data: dict) -> Path:
	"""Write a human-readable Markdown report from evaluation output data."""
	file_path = get_evaluation_markdown_file()

	lines: list[str] = []
	parsed = datetime.strptime(output_data["run_at"][:10], "%d-%m-%Y")
	formatted_date = parsed.strftime("%d/%m/%Y")
	lines.append(f"\n{formatted_date}")
	lines.append(f"{output_data['total']} Jobs")
	lines.append(f"{output_data['model'].split('/', 1)[-1]}\n")
	lines.append("---\n")

	for idx, job in enumerate(output_data["results"], 1):
		lines.append(f"# {idx}. {job['title']}")
		lines.append(f"_{job.get('url', 'N/A')}_")
		if job.get("easy_apply"):
			lines.append("_Easy Apply_")
		if job.get("remote"):
			lines.append("_Remote_")
		lines.append(f"{job.get('evaluation', 'N/A')}\n")
		lines.append("---\n")

	easy_apply_urls = [
		job.get("url", "N/A") for job in output_data["results"] if job.get("easy_apply")
	]
	other_urls = [
		job.get("url", "N/A")
		for job in output_data["results"]
		if not job.get("easy_apply")
	]

	if easy_apply_urls:
		lines.append("# Easy Apply\n")
		for i, url in enumerate(easy_apply_urls, 1):
			lines.append(f"{i}. {url}")
		lines.append("")

	if other_urls:
		lines.append("# Custom Apply\n")
		for i, url in enumerate(other_urls, 1):
			lines.append(f"{i}. {url}")

	file_path.write_text("\n".join(lines), encoding="utf-8")
	return file_path


def main(site_name: str = "") -> None:
	"""Read the latest evaluation JSON and generate a Markdown report."""
	input_file = get_latest_evaluation_file(site_name)
	if not input_file:
		logger.error("No evaluation JSON file found. Run job-rate first.")
		return

	logger.info("Reading: %s", input_file.name)
	data = load_json_safe(input_file)
	if not data:
		logger.error("Could not load data from %s", input_file.name)
		return

	output_path = write_markdown_report(data)
	logger.info("Report written to %s", output_path.name)


if __name__ == "__main__":
	setup_logging()
	main()
