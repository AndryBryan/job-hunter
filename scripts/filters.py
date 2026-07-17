"""Post-search filtering for job results."""

import re
import unicodedata
from typing import Any


def filter_by_field(
	job_list: list[dict[str, Any]],
	allowed_values: list[str],
	field: str = "job_type",
) -> list[dict[str, Any]]:
	"""Filter job entries by a given field's allowed values.

	Comparison is case-insensitive. An empty string in allowed_values also
	keeps entries where the field is empty/null/falsy (e.g. None, [], "").
	Empty allowed_values returns the list unchanged (no filtering).
	"""
	if not allowed_values:
		return job_list
	normalized = {v.lower() for v in allowed_values if v}
	allow_empty = "" in allowed_values

	def _matches(job: dict[str, Any]) -> bool:
		value = job.get(field)
		if allow_empty and not value:
			return True
		if isinstance(value, list):
			return any(isinstance(v, str) and v.lower() in normalized for v in value)
		return isinstance(value, str) and value.lower() in normalized

	return [job for job in job_list if _matches(job)]


def _strip_accents(text: str) -> str:
	"""Remove accents/diacritics from a string, leaving plain ASCII."""
	return unicodedata.normalize("NFKD", text).encode("ASCII", "ignore").decode("ASCII")


def filter_by_blacklist(
	job_list: list[dict[str, Any]],
	keywords: list[str],
	field: str = "title",
) -> list[dict[str, Any]]:
	"""Remove entries whose field contains any blacklisted keyword.

	Comparison is case-insensitive whole-word match using word boundaries.
	Accents/diacritics are stripped before matching — "técnico" matches "tecnico".
	Empty keywords returns the list unchanged (no filtering).
	"""
	if not keywords:
		return job_list
	normalized_keywords = [_strip_accents(kw) for kw in keywords]
	patterns = [
		re.compile(rf"\b{re.escape(kw)}\b", re.IGNORECASE) for kw in normalized_keywords
	]

	def _excluded(job: dict[str, Any]) -> bool:
		value = job.get(field)
		if not isinstance(value, str):
			return False
		value_normalized = _strip_accents(value)
		return any(p.search(value_normalized) for p in patterns)

	return [job for job in job_list if not _excluded(job)]
