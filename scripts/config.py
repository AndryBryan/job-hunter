"""Centralized configuration for job-hunter.

All config values are loaded from .env at import time. Import this module
anywhere to get full access to env vars, selectors, timing, and search defaults.
"""

import os
from pathlib import Path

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

HEADLESS: bool = False
LOG_LEVEL: str = "DEBUG"

USER_AGENT: str = "JobHunter/1.0 (+https://github.com/job-hunter)"

CHECK_LOGIN: bool = os.environ.get("CHECK_LOGIN", "false").strip().lower() == "true"
AUTO_CAPTCHA: bool = os.environ.get("AUTO_CAPTCHA", "false").strip().lower() == "true"

if CHECK_LOGIN:
	LOGIN_EMAIL: str = _require("LOGIN_EMAIL")
	LOGIN_PASSWORD: str = _require("LOGIN_PASSWORD")
else:
	LOGIN_EMAIL: str = ""
	LOGIN_PASSWORD: str = ""

LLM_MODEL: str = _require("LLM_MODEL")

# ─── LLM ──────────────────────────────────────────────────────────────────────

_validate_api_key()
LLM_RETRY_ATTEMPTS: int = 4


# ─── Paths ─────────────────────────────────────────────────────────────────────

RESUME_FILE: Path = Path(__file__).parent.parent / "input" / "resume.txt"


# ─── Timing ───────────────────────────────────────────────────────────────────

BROWSER_RETRY_TIMEOUT: int = 3
BROWSER_MAX_RETRIES: int = 3
CAPTCHA_TIMEOUT: int = 120

RETRY_MAX_ATTEMPTS: int = 3
RETRY_BASE_DELAY: float = 10.0
RETRY_MAX_DELAY: float = 120.0


class Sleep:
	"""Sleep duration ranges for human-like delays (in seconds)."""

	POLL = 1
	MICRO = (0.2, 0.6)
	SHORT = (4, 6)
	MEDIUM = (7, 10)
	LONG = (10, 15)


# ─── Indeed base URL + search URL (shared with json_extractor) ───────────────

INDEED_BASE_URL: str = "https://br.indeed.com"


class IndeedURL:
	"""URL patterns and paths for Indeed."""

	JOB_VIEW_PATH = "viewjob?jk="
	JOBS_SEARCH_PATH = "jobs?"


# ─── Search configuration ─────────────────────────────────────────────────────

# ─── Rio Vagas feed ingestion ─────────────────────────────────────────────────

# Pages fetched per run (small-batch, cursor-resumable ingestion). The batch
# size is the only per-invocation bound; termination across resumed runs is
# guaranteed by the feed itself ending (empty page), the optional days_back
# date cutoff (when the profile sets it), or the time-based resume boundary
# (re-reaching already-ingested posted time), so no separate hard page ceiling
# or default cutoff is needed.
RIOVAGAS_BATCH_PAGES: int = 3
# Feed HTTP timeout (seconds).
RIOVAGAS_FEED_TIMEOUT: int = 60
# Per-request retry/backoff for transient feed failures.
RIOVAGAS_RETRY_ATTEMPTS: int = 3
RIOVAGAS_RETRY_BACKOFF: float = 10.0
# Base path for the resume cursor persisted between runs. The cursor is
# date-scoped: ``riovagas_state.py`` derives ``.riovagas_state_<date>.json``
# from this base so each calendar day starts a fresh ingestion.
RIOVAGAS_STATE_FILE: Path = (
	Path(__file__).parent.parent / "output" / ".riovagas_state.json"
)

# Rio Vagas detail-page noise classes inside ``div.entry-content``.
# Elements with any of these CSS classes have their text suppressed during
# description extraction (share bars, related-job lists, ads, etc.).
RIOVAGAS_NOISE_CLASSES: frozenset[str] = frozenset(
	{
		"vce-share-bar",
		"veja-tambem",
		"mailster-post-form",
		"btn-candidatar",
		"code-block",
		"mais-acessadas-wptouch",
	}
)

SORT_OPTIONS = {"relevance", "date"}
