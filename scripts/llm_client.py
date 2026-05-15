"""LLM client for job candidate rating using litellm."""

import random
import re
import time
from typing import Any

import litellm
from litellm.exceptions import (
	AuthenticationError,
	InternalServerError,
	RateLimitError,
	ServiceUnavailableError,
)
from litellm.types.utils import ModelResponse

from scripts.config import LLM_RETRY_ATTEMPTS, Sleep
from scripts.logger import get_logger
from scripts.utils import get_retry_delay


litellm.suppress_debug_info = True

logger = get_logger("llm_client")


class APIError(RuntimeError):
	pass


SYSTEM_PROMPT = """You are an HR recruiter evaluating a candidate for a job opening. Given the candidate's resume and the job details below, provide:
Whether you would select this candidate to interview (Yes/No);
A fit rating from 0 to 10;
A brief justification for the answers, with Pros and Cons. Keep it very brief and objective, don't exceed one paragraph."""

logger.debug("System prompt: %s", SYSTEM_PROMPT)


def _build_messages(
	resume_text: str,
	title: str,
	location: str | None,
	remote: bool | None,
	job_description: str,
) -> list[dict[str, Any]]:
	remote_text = "Yes" if remote else "No"
	return [
		{"role": "system", "content": SYSTEM_PROMPT},
		{
			"role": "user",
			"content": (
				"CANDIDATE RESUME:\n"
				f"{resume_text}\n\n"
				f"JOB TITLE: {title}\n"
				f"LOCATION: {location or 'Not specified'}\n"
				f"REMOTE: {remote_text}\n\n"
				"JOB DESCRIPTION:\n"
				f"{job_description}"
			),
		},
	]


def _call_llm(
	model: str,
	messages: list[dict[str, Any]],
) -> str:
	kwargs: dict[str, Any] = {
		"model": model,
		"messages": messages,
		"timeout": 60,
	}

	try:
		response = litellm.completion(**kwargs)
		assert isinstance(response, ModelResponse)
	except AuthenticationError as e:
		raise RuntimeError(
			f"Authentication failed for model '{model}'. "
			"Check your API key is set correctly in the corresponding env var."
		) from e
	except (InternalServerError, RateLimitError, ServiceUnavailableError) as e:
		code = e.status_code
		msg = e.message
		match = re.search(r'"message"\s*:\s*"([^"]+)"', str(e))
		if match:
			msg = match.group(1)
		raise APIError(f"Code {code} — {msg}") from e
	except Exception as e:
		raise APIError(f"LLM API error: {e}") from e

	raw_content = response.choices[0].message.content

	if raw_content is None:
		raise ValueError("Model returned empty response (content was None).")

	return raw_content


def _api_call_with_retry(
	model: str,
	messages: list[dict[str, Any]],
	is_first: bool,
) -> str:
	"""Call LLM with pre-call sleep and retry on API errors."""
	max_attempts = 1 + LLM_RETRY_ATTEMPTS

	for attempt in range(max_attempts):
		if attempt == 0 and is_first:
			delay = random.uniform(*Sleep.SHORT)
		elif is_first:
			delay = get_retry_delay(attempt - 1)
		else:
			delay = get_retry_delay(attempt)

		time.sleep(delay)

		try:
			return _call_llm(model, messages)
		except APIError as e:
			if attempt < max_attempts - 1:
				logger.warning(
					"API error (attempt %d/%d), retrying in %.1fs: %s",
					attempt + 1,
					max_attempts,
					delay,
					e,
				)
				continue
			raise RuntimeError(
				f"LLM API failed after {max_attempts} attempts: {e}"
			) from e

	raise RuntimeError("Unreachable — max_attempts is always >= 1")


def rate(
	resume_text: str,
	title: str,
	location: str | None,
	remote: bool | None,
	job_description: str,
	model: str,
) -> str:
	base_messages = _build_messages(
		resume_text, title, location, remote, job_description
	)

	# API call with retry on API errors
	return _api_call_with_retry(model, base_messages, is_first=True)
