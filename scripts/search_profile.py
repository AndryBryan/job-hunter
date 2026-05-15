"""Search profile validation and normalization."""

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


def build_profile_key(profile: dict[str, Any]) -> str:
	"""Build a unique key from a search profile."""
	return f"{profile['query']} ({profile['location']})"


def validate_profile(profile: dict[str, Any], idx: int) -> dict[str, Any]:
	"""Validate and normalize a single search profile.

	Args:
		profile: The search profile dict to validate.
		idx: The profile index for error messages.

	Returns:
		Normalized profile with provided fields converted to correct types.

	Raises:
		ValueError: If validation fails.
	"""
	if not profile.get("query"):
		raise ValueError(f"Profile {idx}: 'query' is required and cannot be empty.")
	if not profile.get("location"):
		raise ValueError(f"Profile {idx}: 'location' is required and cannot be empty.")

	if not isinstance(profile["query"], str) or not profile["query"].strip():
		raise ValueError(f"Profile {idx}: 'query' must be a non-empty string.")

	if not isinstance(profile["location"], str) or not profile["location"].strip():
		raise ValueError(f"Profile {idx}: 'location' must be a non-empty string.")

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
		results_per_page = convert_to_int(
			profile["results_per_page"], "results_per_page", idx
		)
		validate_int_range(results_per_page, "results_per_page", idx, min_val=1)
		result["results_per_page"] = results_per_page

	if "sort" in profile:
		sort = profile["sort"]
		validate_enum(sort, "sort", idx, SORT_OPTIONS)
		result["sort"] = sort

	return result


_DEFAULT_MARKER = "_defaults"


def extract_defaults(
	profiles: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
	"""Extract the _defaults entry from the profile list.

	Args:
		profiles: Raw profile list from JSON.

	Returns:
		Tuple of (defaults_dict, list of actual search profiles).
	"""
	defaults: dict[str, Any] = {}
	remaining: list[dict[str, Any]] = []
	for profile in profiles:
		if _DEFAULT_MARKER in profile:
			defaults = profile[_DEFAULT_MARKER]
		else:
			remaining.append(profile)
	return defaults, remaining


def validate_profiles(profiles: list[dict[str, Any]]) -> list[dict[str, Any]]:
	"""Validate and normalize a list of search profiles.

	Args:
		profiles: List of search profile dicts.

	Returns:
		List of normalized profiles with defaults applied.

	Raises:
		ValueError: If profiles is empty or validation fails.
	"""
	if not profiles:
		raise ValueError("search_profiles.json is empty.")

	defaults, profile_list = extract_defaults(profiles)

	if not profile_list:
		raise ValueError(
			"search_profiles.json has no search profiles (only _defaults)."
		)

	validated = []
	for idx, profile in enumerate(profile_list):
		merged = {**defaults, **profile}
		locations = merged["location"]
		if isinstance(locations, str):
			locations = [locations]
		if not isinstance(locations, list) or not locations:
			raise ValueError(
				f"Profile {idx}: 'location' must be a non-empty string or list of strings."
			)
		for loc in locations:
			if not isinstance(loc, str) or not loc.strip():
				raise ValueError(
					f"Profile {idx}: each location must be a non-empty string, got {loc!r}"
				)
			loc_profile = {**merged, "location": loc.strip()}
			normalized = validate_profile(loc_profile, idx)
			validated.append(normalized)

	return validated
