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
INDEED_BASE_URL: str = "https://br.indeed.com"
INDEED_LOGIN_URL: str = "https://secure.indeed.com/auth"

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

	SHORT = (4, 6)
	MEDIUM = (7, 10)
	LONG = (10, 15)
	MICRO = (0.2, 0.6)
	POLL = 1


# ─── Browser selectors ────────────────────────────────────────────────────────


class Selector:
	"""CSS selectors used throughout the application."""

	JOB_LINK = "a[data-jk]"
	NO_RESULTS = ".jobsearch-NoResult-messageContainer"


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

MAX_PAGES: int = 100

SORT_OPTIONS = {"relevance", "date"}

# Post-search filtering — applied after scraping, before saving.
# Empty list means no filtering. Values are case-insensitive.
WHITELISTED_JOB_TYPES: list[str] = ["", "Efetivo/CLT", "Tempo Integral"]
BLACKLISTED_TITLE_WORDS: list[str] = [
	"estágio",
	"estagiário",
	"jovem",
	"PCD",
	"deficiência",
	"exclusivo",
	"pleno",
	"PL",
	"sênior",
	"SR",
	"especialista",
	"técnico de",
	"técnico em",
	"operador",
	"ajudante",
	"encarregado",
	"cozinha",
	"cozinheiro",
	"pizzaiolo",
	"confeiteiro",
	"vendedor",
	"atendente",
	"comercial",
	"supervisor",
	"inspetor",
	"monitor",
	"gestor",
	"gerente",
	"coordenador",
	"chefe",
	"líder",
	"marketing",
	"laboratório",
	"microbiologia",
	"farmácia",
	"nutrição",
	"civil",
	"mecânico",
	"mecânica",
	"TI",
]
