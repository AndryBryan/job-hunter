"""Logging configuration for job-hunter."""

import logging

from scripts.config import LOG_LEVEL


VALID_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR"})


def get_logger(name: str) -> logging.Logger:
	return logging.getLogger(f"job-hunter.{name}")


def setup_logging() -> None:
	log_level = LOG_LEVEL.upper()
	if log_level not in VALID_LEVELS:
		raise ValueError(
			f"Invalid LOG_LEVEL '{log_level}'. Valid options: {', '.join(sorted(VALID_LEVELS))}"
		)
	numeric_level = getattr(logging, log_level)

	jh_logger = logging.getLogger("job-hunter")
	jh_logger.setLevel(numeric_level)
	jh_logger.handlers.clear()

	handler = logging.StreamHandler()
	handler.setLevel(numeric_level)
	handler.setFormatter(logging.Formatter("[%(levelname)s] %(message)s"))
	jh_logger.addHandler(handler)
