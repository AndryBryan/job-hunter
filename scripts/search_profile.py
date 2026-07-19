"""Search profile / feed-filter loading, validation and normalization.

Each site has its own input file (``input/search_profiles_<site>.json``).

* Indeed uses a list of per-query **search profiles** (each becomes one
  server-side search request).
* Rio Vagas uses a single **feed-filter object**: the entire public RSS feed is
  downloaded first, then filtered client-side by positive/negative keywords.

Both are normalized to a list of validated dicts tagged with ``site`` and
``_profile_key`` so the orchestrator's generic loop works for either shape.
Rio Vagas yields exactly one element (the filter object).
"""

from pathlib import Path
from typing import Any

from scripts.config import SORT_OPTIONS


def convert_to_int(value: Any, field_name: str, profile_idx: int) -> int | None:
	"""Convert a value to integer, raising descriptive error on failure."""
	if value is None:
		return None
	if isinstance(value, int):
		return value
	if isinstance(value, str):
		try:
			return int(value)
		except ValueError as err:
			raise ValueError(
				f"Profile {profile_idx}: '{field_name}' must be an integer, got '{value}'"
			) from err
	raise ValueError(
		f"Profile {profile_idx}: '{field_name}' must be an integer, got {type(value).__name__}"
	)


def validate_int_range(
	value: int | None,
	field_name: str,
	profile_idx: int,
	min_val: int | None = None,
	max_val: int | None = None,
) -> None:
	"""Validate an integer is within acceptable range."""
	if value is None:
		return
	if min_val is not None and value < min_val:
		raise ValueError(
			f"Profile {profile_idx}: '{field_name}' must be at least {min_val}, got {value}"
		)
	if max_val is not None and value > max_val:
		raise ValueError(
			f"Profile {profile_idx}: '{field_name}' must be at most {max_val}, got {value}"
		)


def validate_enum(
	value: Any, field_name: str, profile_idx: int, valid_options: set[str]
) -> None:
	"""Validate a value is in the allowed set."""
	if value is not None and value not in valid_options:
		raise ValueError(
			f"Profile {profile_idx}: '{field_name}' must be one of {sorted(valid_options)}, got '{value}'"
		)


def build_profile_key(site: str, profile: dict[str, Any]) -> str:
	"""Build a unique, human-readable key for a profile within its site.

	The key shape is site-specific because the search semantics differ:
	Indeed's ``query`` is sent *server-side* as a URL param (pre-filtered
	results), while Rio Vagas has no search API at all — it downloads the full
	feed and applies a single client-side keyword filter. The Rio Vagas key
	therefore reflects a *filter*, not a *query*.
	"""
	if site == "indeed":
		location = profile.get("location", "")
		return f"{profile['query']} ({location})"
	if site == "riovagas":
		positive = profile.get("positive_keywords", [])
		label = ", ".join(positive[:3]) if positive else "all"
		return f"riovagas-filter [{label}]"
	return f"{profile.get('query', 'unknown')}"


def _validate_indeed(profile: dict[str, Any], idx: int) -> dict[str, Any]:
	"""Validate and normalize an Indeed search profile."""
	if not profile.get("query") or not isinstance(profile["query"], str) or not profile["query"].strip():
		raise ValueError(f"Profile {idx}: 'query' is required and must be a non-empty string.")
	if not profile.get("location") or not isinstance(profile["location"], str) or not profile["location"].strip():
		raise ValueError(f"Profile {idx}: 'location' is required and must be a non-empty string.")

	result: dict[str, Any] = {
		"query": profile["query"].strip(),
		"location": profile["location"].strip(),
	}

	if "radius" not in profile:
		raise ValueError(f"Profile {idx}: 'radius' is required.")
	radius = convert_to_int(profile["radius"], "radius", idx)
	validate_int_range(radius, "radius", idx, min_val=0)
	result["radius"] = radius

	if "days_back" in profile:
		days_back = convert_to_int(profile["days_back"], "days_back", idx)
		validate_int_range(days_back, "days_back", idx, min_val=0)
		result["days_back"] = days_back

	if "results_per_page" in profile:
		results_per_page = convert_to_int(profile["results_per_page"], "results_per_page", idx)
		validate_int_range(results_per_page, "results_per_page", idx, min_val=1)
		result["results_per_page"] = results_per_page

	if "sort" in profile:
		validate_enum(profile["sort"], "sort", idx, SORT_OPTIONS)
		result["sort"] = profile["sort"]

	return result


def _validate_riovagas_filter(profile: dict[str, Any], idx: int = 0) -> dict[str, Any]:
	"""Validate and normalize the single Rio Vagas feed filter object.

	Rio Vagas exposes no search API: the entire public RSS feed is downloaded
	first, then filtered client-side. The filter is a single global object (not
	a list of per-query profiles) with:

	* ``days_back`` — feed ingestion cutoff (stop paging past it).
	* ``positive_keywords`` — keep a job if ANY matches its title OR a ``<category>`` tag (case/accent-insensitive substring).
	* ``negative_keywords`` — drop a job if ANY matches (even if it also matched a positive keyword).

	Locations are just positive keywords like the others.
	"""
	positive = profile.get("positive_keywords")
	if positive is None:
		positive = []
	if not isinstance(positive, list) or not all(
		isinstance(k, str) and k.strip() for k in positive
	):
		raise ValueError(
			"Filter: 'positive_keywords' must be a list of non-empty strings."
		)

	negative = profile.get("negative_keywords", [])
	if not isinstance(negative, list) or not all(
		isinstance(k, str) and k.strip() for k in negative
	):
		raise ValueError(
			"Filter: 'negative_keywords' must be a list of non-empty strings."
		)

	result: dict[str, Any] = {
		"positive_keywords": [k.strip() for k in positive],
		"negative_keywords": [k.strip() for k in negative],
	}

	if "days_back" in profile:
		days_back = convert_to_int(profile["days_back"], "days_back", idx)
		validate_int_range(days_back, "days_back", idx, min_val=0)
		result["days_back"] = days_back

	return result


_VALIDATORS = {
	"indeed": _validate_indeed,
	"riovagas": _validate_riovagas_filter,
}


def profiles_file_for(site: str) -> Path:
	"""Return the profile file path for a site."""
	return Path(__file__).resolve().parent.parent / "input" / f"search_profiles_{site}.json"


def extract_defaults(raw: Any) -> dict[str, Any]:
	"""Extract the ``_defaults`` object from a profile file payload.

	Supports both shapes: an Indeed-style list (where one entry may carry
	``_defaults``) and a Rio Vagas-style single filter object (which may itself
	contain ``_defaults``).
	"""
	if isinstance(raw, dict):
		value = raw.get("_defaults")
		return value if isinstance(value, dict) else {}
	if isinstance(raw, list):
		for entry in raw:
			if isinstance(entry, dict) and "_defaults" in entry:
				value = entry["_defaults"]
				if isinstance(value, dict):
					return value
	return {}


def load_profiles_for_site(site: str, profiles_file: Path) -> list[dict[str, Any]]:
	"""Load and validate profiles/filters for a single site from its file.

	Indeed uses a list of per-query search profiles. Rio Vagas uses a single
	global feed filter object (no per-query search). Both are normalized to a
	list of validated dicts tagged with ``site`` and ``_profile_key`` so the
	orchestrator's generic loop is undisturbed. Rio Vagas yields exactly one
	element (the filter object).
	"""
	import json

	if site not in _VALIDATORS:
		from scripts.sites.registry import SITES

		available = ", ".join(sorted(SITES))
		raise ValueError(f"Unknown site '{site}'. Available sites: {available}.")

	if not profiles_file.exists():
		raise FileNotFoundError(
			f"Profile file not found at {profiles_file}. Create it with your {site} search profiles."
		)

	with profiles_file.open(encoding="utf-8") as f:
		raw = json.load(f)

	defaults = extract_defaults(raw)

	if site == "riovagas":
		# The Rio Vagas file is a single filter object (or wrapped in a list).
		filter_obj = raw if isinstance(raw, dict) else next(
			(e for e in raw if isinstance(e, dict) and "_defaults" not in e), {}
		)
		merged = {**defaults, **filter_obj}
		merged.pop("_defaults", None)
		merged.pop("_comment", None)
		merged.pop("_schema", None)
		normalized = _VALIDATORS[site](merged, 0)
		normalized["site"] = site
		normalized["_profile_key"] = build_profile_key(site, normalized)
		return [normalized]

	validated: list[dict[str, Any]] = []
	for idx, profile in enumerate(raw):
		if not isinstance(profile, dict) or "_defaults" in profile:
			continue
		merged = {**defaults, **profile}

		# Indeed supports multiple locations per profile (string or list).
		# Expand into one validated profile per (query, location) pair.
		location = merged.get("location")
		if isinstance(location, str):
			location = [location]
		if not isinstance(location, list) or not all(
			isinstance(loc, str) and loc.strip() for loc in location
		):
			raise ValueError(
				f"Profile {idx}: 'location' must be a non-empty string or list of strings."
			)
		for loc in location:
			loc_profile = {**merged, "location": loc.strip()}
			normalized = _VALIDATORS[site](loc_profile, idx)
			normalized["site"] = site
			normalized["_profile_key"] = build_profile_key(site, normalized)
			validated.append(normalized)

	if not validated:
		raise ValueError(f"{profiles_file.name} has no search profiles.")

	return validated
