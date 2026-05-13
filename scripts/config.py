"""Centralized configuration for job-hunter.

All config values are loaded from .env at import time. Import this module
anywhere to get full access to env vars, selectors, timing, and search defaults.
"""

import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv


load_dotenv()


def _require(key: str) -> str:
	"""Read a required env var, raising a clear error if missing."""
	value = os.environ.get(key)
	if not value:
		raise ValueError(
			f"Missing required environment variable: {key}. Set it in your .env file."
		)
	return value


def _validate_api_key() -> None:
	"""Ensure at least one LLM provider API key is set in the environment."""
	found = any(
		k.endswith("_API_KEY") and bool(v.strip()) for k, v in os.environ.items()
	)
	if not found:
		raise ValueError("No LLM provider API key found in .env file.")


# ─── Environment ──────────────────────────────────────────────────────────────

HEADLESS: bool = _require("HEADLESS").lower() == "true"
BASE_URL: str = _require("BASE_URL")
LOGIN_EMAIL: str = _require("LOGIN_EMAIL")
LOGIN_PASSWORD: str = _require("LOGIN_PASSWORD")
LOGIN_URL: str = _require("LOGIN_URL")
LOG_LEVEL: str = _require("LOG_LEVEL")
LLM_MODEL: str = _require("LLM_MODEL")

# ─── LLM ──────────────────────────────────────────────────────────────────────

_validate_api_key()
LLM_RETRY_ATTEMPTS: int = 2


# ─── Paths ─────────────────────────────────────────────────────────────────────

RESUME_FILE: Path = Path(__file__).parent.parent / "input" / "resume.txt"


# ─── Timing ───────────────────────────────────────────────────────────────────

TIMEOUT: int = 20
MAX_WAIT_RETRIES: int = 3
CAPTCHA_TIMEOUT_SECONDS: int = 60

RETRY_MAX_ATTEMPTS: int = 3
RETRY_BASE_DELAY: float = 10.0
RETRY_MAX_DELAY: float = 60.0


class Sleep:
	"""Sleep duration ranges for human-like delays (in seconds)."""

	SHORT = (5, 7)
	MEDIUM = (7, 10)
	LONG = (10, 15)
	MICRO = (0.1, 0.25)
	POLL = 1


# ─── Browser selectors ────────────────────────────────────────────────────────


class Selector:
	"""CSS selectors used throughout the application."""

	JOB_LINK = "a[data-jk]"


# ─── Auth selectors ───────────────────────────────────────────────────────────


class AuthSelector:
	"""Selectors for authentication flows (Google login)."""

	GOOGLE_EMAIL_INPUT = 'input[name="identifier"]'
	GOOGLE_PASSWORD_INPUT = 'input[type="password"]'


# ─── Indeed selectors ─────────────────────────────────────────────────────────


class IndeedSelector:
	"""CSS selectors for Indeed pages."""

	DESCRIPTION_PRIMARY = "#jobDescriptionText"
	DESCRIPTION_SECONDARY = ".jobsearch-BodyContainer"


class IndeedURL:
	"""URL patterns and paths for Indeed."""

	JOB_VIEW_PATH = "viewjob?jk="
	JOBS_SEARCH_PATH = "jobs?"


# ─── Search configuration ─────────────────────────────────────────────────────

DEFAULT_PROFILE: dict[str, Any] = {
	"radius": 100,
	"days_back": 14,
	"sort": "date",
	"max_pages": 100,
	"job_type": None,
	"site_type": "all",
	"results_per_page": 50,
}

SORT_OPTIONS = {"relevance", "date"}
SITE_TYPE_OPTIONS = {"all", "jobsite", "employer"}
JOB_TYPE_OPTIONS = {
	"efetivo",
	"temporario",
	"freelancer",
	"estagio",
	"trainee",
	"meio_periodo",
	"tempo_integral",
	"autonomo",
	"voluntario",
	"aprendiz",
	"comissionado",
}
