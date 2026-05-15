"""HTML and JSON extraction utilities for Indeed job pages."""

import json
import re
from typing import Any

from scripts.config import INDEED_BASE_URL, IndeedURL
from scripts.section_parser import extract_description_section


def extract_mosaic_json(html: str, provider_name: str) -> dict[str, Any] | None:
	"""Extract JSON data from Indeed's mosaic provider."""
	# Use a more robust regex to capture the entire JSON object
	pattern = rf'window\.mosaic\.providerData\["{provider_name}"\]\s*=\s*({{.*?}})\s*;'
	match = re.search(pattern, html, re.DOTALL)
	if not match:
		return None
	try:
		return json.loads(match.group(1))
	except json.JSONDecodeError:
		return None


def extract_job_cards(html: str) -> list[dict[str, Any]]:
	"""Extract job cards from search results page."""
	# This function is for search results, not job detail pages, so it remains as is.
	data = extract_mosaic_json(html, "mosaic-provider-jobcards")
	if not data:
		return []
	results = (
		data.get("metaData", {})
		.get("mosaicProviderJobCardsModel", {})
		.get("results", [])
	)
	return results


def build_job_url(jk: str) -> str:
	"""Build a full Indeed job URL from a job key."""
	base = INDEED_BASE_URL.rstrip("/")
	return f"{base}/{IndeedURL.JOB_VIEW_PATH}{jk}"


def extract_job_details(html: str) -> dict[str, Any]:
	"""Extract clean job description text from a job page."""

	# Extract and clean the description block
	_, text = extract_description_section(html)

	return {"job_description": text}
