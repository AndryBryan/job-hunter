"""Rio Vagas (riovagas.com.br) implementation of the ``BaseSite`` contract.

Rio Vagas is a WordPress + Yoast SEO site that exposes a public, paginated
RSS 2.0 feed. Crucially it has **no search API**, so ingestion is a two-stage
pipeline (unlike Indeed's per-query searches):

Stage 1 — Download (``_collect_batch``):
    Page forward from page 1 through the global feed and persist each page's
    raw items to ``output/riovagas_feed_<date>.json`` as-is. Stop when items
    pass the ``days_back`` cutoff, the feed ends, or the time-based resume
    boundary is reached. The run is resumable via a cursor (``riovagas_state``).

Stage 2 — Filter (``filter_saved_feed``):
    Read the saved raw feed and apply the single client-side keyword filter: a
    job is kept if any *positive* keyword matches its title OR a ``<category>``
    tag, and is dropped if any *negative* keyword matches (even if it also
    positive one). Locations are just positive keywords like the others.

The stable dedup key is the numeric ``p`` value from the feed ``<guid>``
(e.g. ``8326294`` from ``?p=8326294``). Each job entry carries the raw fetched
tags in an orderly form. The feed ``<description>`` is stored under the
canonical ``job_description`` key as a truncated plain-text preview (HTML
stripped); the full text replaces it when the detail page is scraped during the
fetch step.
"""

import re
import time
from datetime import datetime, timedelta
from typing import Any
from xml.etree import ElementTree as ET

import requests

from scripts.config import (
	RIOVAGAS_BATCH_PAGES,
	RIOVAGAS_FEED_TIMEOUT,
	RIOVAGAS_NOISE_CLASSES,
	RIOVAGAS_RETRY_ATTEMPTS,
	RIOVAGAS_RETRY_BACKOFF,
	USER_AGENT,
	Sleep,
)
from scripts.logger import get_logger
from scripts.outputs import (
	get_date_string,
	get_discarded_feed_file,
	get_raw_feed_file,
	load_json_safe,
	write_json,
)
from scripts.riovagas_state import (
	_now_iso,
	_parse_posted,
	advance_cursor,
	load_cursor,
	record_batch_telemetry,
	save_cursor,
)
from scripts.section_parser import extract_description_section, html_to_text
from scripts.sites.base import BaseSite, SearchFailure


logger = get_logger("site_riovagas")

RIOVAGAS_BASE_URL = "https://riovagas.com.br"
FEED_URL = f"{RIOVAGAS_BASE_URL}/feed/"


def _extract_guid_id(guid: str) -> str:
	"""Extract the stable numeric job id from a Rio Vagas guid.

	The feed ``<guid>`` is a permalink URL (``https://riovagas.com.br/?p=8326294``);
	the stable identifier is the ``p`` query value (``8326294``). Falls back to
	the raw guid when the pattern is unexpected so ingestion never drops a job.
	"""
	if "p=" in guid:
		return guid.split("p=", 1)[1].split("&", 1)[0].strip()
	return guid


def _normalize_pub_date(raw: str | None) -> str:
	"""Normalize an RFC-822 pubDate to ``DD Mon YYYY HH:MM:SS``.

	Drops the leading weekday (up to the first ``, ``) and the trailing
	timezone offset (any token starting with ``+`` or ``-``), keeping only the
	date/time. Malformed or empty values pass through unchanged so downstream
	date parsing still behaves.
	"""
	text = (raw or "").strip()
	if not text:
		return text
	if "," in text:
		text = text.split(",", 1)[1].strip()
	tokens = [t for t in text.split() if not t.startswith(("+", "-"))]
	return " ".join(tokens)


def _strip_accents(text: str) -> str:
	"""Remove accents/diacritics, leaving plain lowercase ASCII for matching."""
	import unicodedata

	return (
		unicodedata.normalize("NFKD", text)
		.encode("ASCII", "ignore")
		.decode("ASCII")
		.lower()
	)


class RioVagasSite(BaseSite):
	"""Rio Vagas RSS-feed integration."""

	name = "riovagas"

	@property
	def requires_browser(self) -> bool:
		return False

	@property
	def auth_strategy(self):
		return None

	@property
	def base_url(self) -> str:
		return "https://riovagas.com.br"

	@property
	def job_id_field(self) -> str:
		return "job_id"

	@property
	def fetches_details(self) -> bool:
		return True

	def build_job_url(self, job_id: str) -> str:
		return f"{RIOVAGAS_BASE_URL}/?p={job_id}"

	def parse_job_details(self, html: str) -> dict[str, Any] | None:
		"""Extract the full job description from the detail page.

		Rio Vagas renders the body inside ``div.entry-content``. The feed
		description is truncated, so we scrape the detail page for the full
		text and strip the HTML to plain text (consistent with Indeed).
		"""
		_, text = extract_description_section(
			html,
			container_id="entry-content",
			match_attr="class",
			skip_classes=RIOVAGAS_NOISE_CLASSES,
		)
		text = text.strip()
		if not text:
			return None
		return {"job_description": text}

	# ─── Feed retrieval ────────────────────────────────────────────────────

	def _fetch_feed_page(self, page_number: int) -> str | None:
		"""Fetch a single feed page with retry/backoff, or ``None`` if exhausted.

		Transient network errors are retried synchronously with exponential
		backoff so a single flaky response does not silently drop a page of
		jobs.
		"""
		url = FEED_URL if page_number <= 1 else f"{FEED_URL}?paged={page_number}"
		for attempt in range(RIOVAGAS_RETRY_ATTEMPTS):
			try:
				session = requests.Session()
				session.headers.update({"User-Agent": USER_AGENT})
				try:
					response = session.get(url, timeout=RIOVAGAS_FEED_TIMEOUT)
					response.raise_for_status()
					return response.text
				finally:
					session.close()
			except requests.RequestException as error:
				logger.warning(
					"Feed page %d attempt %d failed: %s",
					page_number,
					attempt + 1,
					error,
				)
				if attempt < RIOVAGAS_RETRY_ATTEMPTS - 1:
					time.sleep(RIOVAGAS_RETRY_BACKOFF * (2**attempt))
		logger.error("Feed page %d exhausted retries", page_number)
		return None

	# ─── Parsing (raw tags only) ───────────────────────────────────────────

	def _parse_items(self, xml: str) -> list[dict[str, Any]]:
		"""Parse feed XML into normalized job entries with raw tags."""
		try:
			root = ET.fromstring(xml)
		except ET.ParseError as error:
			logger.error("Failed to parse feed XML: %s", error)
			return []

		items: list[dict[str, Any]] = []
		for item in root.iter("item"):
			title = (item.findtext("title") or "").strip()
			link = (item.findtext("link") or "").strip()
			guid = (item.findtext("guid") or "").strip()
			job_id = _extract_guid_id(guid)
			pub_date = _normalize_pub_date(item.findtext("pubDate"))
			categories = [c.text.strip() for c in item.findall("category") if c.text]
			description = html_to_text(item.findtext("description") or "").strip()

			if not guid or not link:
				continue

			job = {
				"job_id": job_id,
				"title": title,
				"url": link,
				"posted": pub_date,
				"categories": categories,
				"job_description": description,
			}
			items.append(job)
		return items

	# ─── Client-side keyword filtering ───────────────────────────────────────

	@staticmethod
	def _within_days(job: dict[str, Any], days_back: int | None) -> bool:
		"""True if the job falls within the ``days_back`` calendar-day window.

		A falsy/omitted ``days_back`` means no date cutoff: every job is "within
		range" so ingestion continues to the feed's end or the time-based resume
		boundary. Otherwise the cutoff is the start of the calendar day
		``days_back`` days before today (local time) — so the entire target day
		is included rather than a rolling ``now - Nx24h`` window. A
		missing/unparseable ``posted`` date also passes (conservative).
		"""
		if not days_back:
			return True
		pub_date_raw = job.get("posted")
		if not pub_date_raw:
			return True
		pub_date = _parse_posted(pub_date_raw)
		if pub_date is None:
			return True
		local_now = datetime.now().astimezone()
		today = local_now.date()
		target = today - timedelta(days=days_back)
		cutoff = datetime(target.year, target.month, target.day, tzinfo=local_now.tzinfo)
		return pub_date >= cutoff

	@staticmethod
	def _text_matches(job: dict[str, Any], keywords: list[str]) -> list[str]:
		"""Return the subset of ``keywords`` matching the job title OR a category.

		Matching is case- and accent-insensitive. Single-token keywords match as
		whole words (word boundaries) so a short term like ``ti`` does not match
		inside ``Tijuca`` or ``estatistica``; multi-word phrases match as a
		substring anywhere (e.g. ``melhoria contínua``). An empty/omitted
		``keywords`` list returns ``[]`` (caller treats "no keywords" as
		match-all separately). Locations are just keywords like the others.
		"""
		if not keywords:
			return []
		haystacks = [_strip_accents(job.get("title") or "")]
		haystacks += [_strip_accents(c) for c in job.get("categories", [])]

		patterns: dict[str, re.Pattern[str] | None] = {}

		def _pattern(kw: str) -> re.Pattern[str] | None:
			cached = patterns.get(kw)
			if cached is not None or kw in patterns:
				return cached
			needle = _strip_accents(kw)
			# Multi-word phrases keep substring semantics; single tokens use
			# word boundaries to avoid mid-word false positives.
			compiled = (
				re.compile(rf"\b{re.escape(needle)}\b")
				if needle and " " not in needle
				else None
			)
			patterns[kw] = compiled
			return compiled

		matched: list[str] = []
		for kw in keywords:
			pattern = _pattern(kw)
			if pattern is None:
				needle = _strip_accents(kw)
				if needle and any(needle in hay for hay in haystacks):
					matched.append(kw)
			elif any(pattern.search(hay) for hay in haystacks):
				matched.append(kw)
		return matched

	def filter_saved_feed(
		self, filter_obj: dict[str, Any], date_str: str | None = None
	) -> tuple[
		list[dict[str, Any]], list[dict[str, Any]], dict[str, int], dict[str, int]
	]:
		"""Stage 2: apply the keyword filter to the saved raw feed.

		A job is kept when it matches ANY positive keyword (title OR a
		``<category>`` tag). It is dropped if it matches ANY negative keyword —
		even if it also matched a positive one.

		Returns ``(kept, discarded, positive_counts, negative_counts)``:
		* ``kept`` — filtered job entries with a ``matched_keywords`` list.
		* ``discarded`` — every dropped job annotated with ``discard_reason``
			(``"no_positive_match"`` or ``"negative_match"``) and the keywords that
			caused the drop, so rejected postings are auditable rather than lost.
		* ``positive_counts`` — how many kept jobs matched each positive keyword.
		* ``negative_counts`` — how many discarded jobs matched each negative keyword.
		"""
		feed_file = get_raw_feed_file(date_str)
		data = load_json_safe(feed_file)
		raw_jobs = data.get("jobs", []) if data else []

		positive = filter_obj.get("positive_keywords", []) or []
		negative = filter_obj.get("negative_keywords", []) or []

		positive_counts: dict[str, int] = dict.fromkeys(positive, 0)
		negative_counts: dict[str, int] = dict.fromkeys(negative, 0)

		kept: list[dict[str, Any]] = []
		discarded: list[dict[str, Any]] = []
		for job in raw_jobs:
			pos_hits = self._text_matches(job, positive) if positive else ["<all>"]
			neg_hits = self._text_matches(job, negative)
			if not pos_hits:
				dropped = dict(job)
				dropped["discard_reason"] = "no_positive_match"
				discarded.append(dropped)
				continue
			if neg_hits:
				for kw in neg_hits:
					if kw in negative_counts:
						negative_counts[kw] += 1
				dropped = dict(job)
				dropped["matched_keywords"] = pos_hits
				dropped["matched_negative_keywords"] = neg_hits
				dropped["discard_reason"] = "negative_match"
				discarded.append(dropped)
				continue
			for kw in pos_hits:
				if kw in positive_counts:
					positive_counts[kw] += 1
			entry = dict(job)
			entry["matched_keywords"] = pos_hits
			kept.append(entry)

		logger.info(
			"%d jobs kept, %d discarded (%d new raw jobs this run)",
			len(kept),
			len(discarded),
			len(raw_jobs) - getattr(self, "_raw_feed_existing", 0),
		)
		return kept, discarded, positive_counts, negative_counts

	# ─── Search entry point ────────────────────────────────────────────────

	async def _collect_batch(
		self,
		cursor: dict[str, Any],
		days_back: int | None,
		date_str: str,
	) -> tuple[list[SearchFailure], dict[str, Any], bool]:
		"""Stage 1: download one bounded batch of feed pages and persist raw.

		Pages are always scanned forward from page 1 up to
		``max(last_page, 0) + RIOVAGAS_BATCH_PAGES``, so intra-day new postings
		(which prepend in the newest-first feed) are re-fetched on every run
		and deduped by ``job_id``. Paging stops when we pass the ``days_back``
		cutoff, hit an empty page (end of feed), or reach the time-based resume
		boundary (``newest_posted`` anchor).

		Returns ``(failed, advanced_cursor, feed_complete)``.
		"""
		failed: list[SearchFailure] = []

		# Resume anchors from the prior run. The feed is newest-first, so:
		#   * ``resume_newest`` — the newest post already captured (top of the
		#     captured range). Used only to detect when the head rescan has
		#     rejoined previously-ingested territory.
		#   * ``resume_oldest`` — the oldest post already captured (bottom of the
		#     captured range). Used to confirm the jump lands at the true tail.
		#   * ``captured_pages`` — how many feed pages the prior run committed.
		#     Lets us skip the already-captured tail with a forward jump instead
		#     of re-fetching + deduping every page below the rejoin point.
		resume_newest = _parse_posted(cursor.get("newest_posted"))
		resume_oldest = _parse_posted(cursor.get("oldest_posted"))
		captured_pages = cursor.get("captured_pages", 0)
		telemetry = dict(cursor)

		logger.info(
			"Resume window: %d captured pages",
			captured_pages,
		)

		def _checkpoint() -> dict[str, Any]:
			"""Persist the cursor to disk immediately after each page.

			Checkpointing per page (not per batch) means a crash can never lag
			the resume point by more than one page: the raw feed is written and
			the cursor saved together, so a hard kill loses at most the current
			page's progress (re-fetched next run, deduped by job id).
			"""
			nonlocal telemetry, last_page, feed_complete
			advanced = advance_cursor(telemetry, last_page, feed_complete)
			save_cursor(advanced, date_str)
			return advanced

		def _fetch_page(page_number: int) -> list[dict[str, Any]] | None:
			"""Fetch and parse a feed page; return items or ``None`` on failure."""
			xml = self._fetch_feed_page(page_number)
			if not xml:
				failed.append(
					SearchFailure(kind="feed_page", site=self.name, page=page_number)
				)
				return None
			items = self._parse_items(xml)
			if not items:
				# Empty page => end of feed.
				logger.info("Reached end of feed at page %d", page_number)
				return None
			return items

		def _raw_feed_job_count() -> int:
			"""Count distinct jobs currently persisted in the raw feed file."""
			data = load_json_safe(get_raw_feed_file(date_str)) or {}
			return sum(1 for job in data.get("jobs", []) if job.get("job_id"))

		def _commit(page_number: int, page_items: list[dict[str, Any]]) -> None:
			"""Fold telemetry, persist the page, and advance the resume marker."""
			nonlocal telemetry, last_page
			logger.info(
				"Fetched feed page %d (%d items)",
				page_number,
				len(page_items),
			)
			telemetry = record_batch_telemetry(telemetry, page_number, page_items)
			self._append_raw_feed(page_items, date_str)
			last_page = page_number
			_checkpoint()
			logger.info(
				"Raw feed file now has %d jobs", _raw_feed_job_count()
			)

		def _past_cutoff(page_items: list[dict[str, Any]]) -> bool:
			"""True when the entire page is older than the ``days_back`` cutoff."""
			return not any(self._within_days(job, days_back) for job in page_items)

		last_page = 0
		feed_complete = False

		# ── Phase 1: rescan the head until we rejoin ``resume_newest`` ────────
		# Captures posts prepended since the last run (deduped by job id). Stops
		# at the first page whose newest post is at/below the prior top, or at
		# the cutoff / end-of-feed.
		page_number = 0
		logger.info("Starting head rescan")
		while not feed_complete:
			page_number += 1
			page_items = _fetch_page(page_number)
			if page_items is None:
				feed_complete = True
				break
			page_newest = _parse_posted(page_items[0].get("posted"))
			if (
				resume_newest is not None
				and page_newest is not None
				and page_newest <= resume_newest
			):
				# Rejoined previously-captured territory; this page closes Phase 1.
				logger.info("Resume rejoin at page %d", page_number)
				_commit(page_number, page_items)
				break
			if _past_cutoff(page_items):
				logger.info("Reached date cutoff at page %d", page_number)
				_commit(page_number, page_items)
				feed_complete = True
				break
			_commit(page_number, page_items)
			time.sleep(Sleep.MEDIUM[0])

		rejoin_page = page_number

		# ── Phase 2: jump past the already-captured tail, fill any gap ────────
		# We know ``captured_pages`` pages sit below the rejoin. Skip them with a
		# forward jump, then probe the landing page and walk back linearly if a
		# gap opened (prepends shift the captured tail downward).
		if captured_pages > 0 and not feed_complete:
			jump_to = rejoin_page + captured_pages
			logger.info(
				"Skipping %d captured pages; jumping to page %d",
				captured_pages,
				jump_to,
			)
			probe = _fetch_page(jump_to)
			if probe is None:
				# End of feed before the tail: nothing older to capture here.
				feed_complete = True
			else:
				probe_oldest = _parse_posted(probe[-1].get("posted"))
				if (
					resume_oldest is not None
					and probe_oldest is not None
					and probe_oldest > resume_oldest
				):
					# Gap: the landing page is still newer than the prior tail.
					# Walk back one page at a time until we rejoin it.
					logger.info(
						"Gap detected at jump page %d; walking back",
						jump_to,
					)
					walk = jump_to - 1
					while walk > rejoin_page:
						back = _fetch_page(walk)
						if back is None:
							feed_complete = True
							break
						back_oldest = _parse_posted(back[-1].get("posted"))
						if (
							resume_oldest is not None
							and back_oldest is not None
							and back_oldest <= resume_oldest
						):
							_commit(walk, back)
							logger.info(
								"Walk-back stopped at page %d",
								walk,
							)
							break
						_commit(walk, back)
						walk -= 1
				else:
					# Landing is at/older than the prior tail: correct, no gap.
					logger.info(
						"Jumped to page %d (captured tail skipped)",
						jump_to,
					)
					_commit(jump_to, probe)

		# ── Phase 3: continue forward to advance coverage of older jobs ───────
		# Fetch up to ``RIOVAGAS_BATCH_PAGES`` more pages so posts that appeared
		# below the prior tail (or that the prior batch never reached) are
		# captured. Stops at the cutoff / end-of-feed.
		#
		# Critical: Phase 3 must resume *past* the jump landing, not from the
		# Phase 1 rejoin point. ``page_number`` is owned by Phase 1 and was left
		# at ``rejoin_page``; if reused as-is, Phase 3 would re-scan already
		# captured tail pages (the 17 -> 2,3,4 bug). When Phase 2 ran, start one
		# page beyond the jump; on a fresh run (no captured tail) start one page
		# beyond the head rescan.
		phase3_start = (
			jump_to if (captured_pages > 0 and not feed_complete) else rejoin_page
		)
		page_number = phase3_start
		if not feed_complete:
			logger.info(
				"Advancing coverage of older jobs (up to %d more pages)",
				RIOVAGAS_BATCH_PAGES,
			)
			for _ in range(RIOVAGAS_BATCH_PAGES):
				page_number += 1
				page_items = _fetch_page(page_number)
				if page_items is None:
					feed_complete = True
					break
				if _past_cutoff(page_items):
					logger.info(
						"Reached date cutoff at page %d", page_number
					)
					_commit(page_number, page_items)
					feed_complete = True
					break
				_commit(page_number, page_items)
				time.sleep(Sleep.MEDIUM[0])

		advanced = advance_cursor(telemetry, last_page, feed_complete)
		return failed, advanced, feed_complete

	def _build_meta(
		self,
		date_str: str,
		raw_jobs: list[dict[str, Any]],
		kept: int,
		discarded: int,
		days_back: int | None,
		positive_counts: dict[str, int] | None = None,
		negative_counts: dict[str, int] | None = None,
		cursor: dict[str, Any] | None = None,
	) -> dict[str, Any]:
		"""Assemble the structured telemetry block shared by Rio Vagas outputs.

		``meta`` summarizes the whole-day ingestion so totals, pagination and
		date ranges are queryable from the output files themselves rather than
		only from logs. ``keyword_matches`` records how many kept/discarded jobs
		matched each positive/negative keyword (aggregate counters, distinct from
		the per-job ``matched_keywords`` list). Source of truth for
		pagination/date extremes is the date-scoped cursor (accumulated across
		resumable batches).
		"""
		cursor = cursor or load_cursor(date_str)

		cutoff_iso: str | None = None
		if days_back:
			local_now = datetime.now().astimezone()
			today = local_now.date()
			target = today - timedelta(days=days_back)
			cutoff_iso = datetime(
				target.year, target.month, target.day, tzinfo=local_now.tzinfo
			).isoformat()

		# Date extremes reflect the actual jobs written to this output, not the
		# resume cursor (which is an ingestion anchor and may be sparse after a
		# retry). Derive them from ``raw_jobs`` so the summary is always accurate.
		oldest_posted = None
		newest_posted = None
		for job in raw_jobs:
			posted = _parse_posted(job.get("posted"))
			if posted is None:
				continue
			if oldest_posted is None or posted < oldest_posted:
				oldest_posted = posted
			if newest_posted is None or posted > newest_posted:
				newest_posted = posted

		return {
			"generated_at": _now_iso(),
			"total_raw_jobs": len(raw_jobs),
			"kept": kept,
			"discarded": discarded,
			"captured_pages": cursor.get("captured_pages", 0),
			"oldest_posted": oldest_posted.isoformat() if oldest_posted else None,
			"newest_posted": newest_posted.isoformat() if newest_posted else None,
			"feed_complete": cursor.get("feed_complete", False),
			"days_back": days_back,
			"days_back_cutoff": cutoff_iso,
			"keyword_matches": {
				"positive": positive_counts or {},
				"negative": negative_counts or {},
			},
		}

	def _write_discarded_feed(
		self,
		discarded: list[dict[str, Any]],
		meta: dict[str, Any],
		date_str: str,
	) -> None:
		"""Persist the discarded postings for a date (overwrite, deterministic).

		The discarded set is a pure function of (raw feed, filter), so it is
		recomputed and overwritten on every Stage 2 pass (initial and retries),
		mirroring how the filtered list is rebuilt each run. The shared ``meta``
		block is written alongside for traceability.
		"""
		write_json(
			get_discarded_feed_file(date_str),
			{"meta": meta, "jobs": discarded},
		)

	def _write_raw_feed(
		self,
		raw_jobs: list[dict[str, Any]],
		meta: dict[str, Any],
		date_str: str,
	) -> None:
		"""Persist the full raw feed with its ``meta`` block (overwrite)."""
		write_json(
			get_raw_feed_file(date_str),
			{"meta": meta, "jobs": raw_jobs},
		)
		logger.debug("Raw feed file now has %d jobs", len(raw_jobs))

	def _append_raw_feed(
		self, page_items: list[dict[str, Any]], date_str: str, exclude_id: str = ""
	) -> None:
		"""Append a page's raw items to the per-date raw feed file (deduped).

		Preserves any existing ``meta`` block so it is not clobbered mid-ingestion;
		the authoritative ``meta`` (with totals) is rewritten at Stage 2.
		"""
		feed_file = get_raw_feed_file(date_str)
		existing = load_json_safe(feed_file) or {}
		seen: dict[str, dict[str, Any]] = {
			job.get("job_id"): job
			for job in existing.get("jobs", [])
			if job.get("job_id")
		}
		for job in page_items:
			job_id = job.get("job_id")
			if not job_id or job_id == exclude_id or job_id in seen:
				continue
			seen[job_id] = job
		payload: dict[str, Any] = {"jobs": list(seen.values())}
		if "meta" in existing:
			payload["meta"] = existing["meta"]
		write_json(feed_file, payload)

	async def search(
		self,
		page,  # noqa: ARG002
		profiles: list[dict[str, Any]],
		seen_job_keys: set[str],  # noqa: ARG002
		job_list: list[dict[str, Any]],
		jobs_per_profile: dict[str, dict[str, int]],  # noqa: ARG002
		query_all_keys: dict[str, set[str]],
	) -> list[SearchFailure]:
		# ``page`` is unused: Rio Vagas is ingested from its public RSS feed
		# (``requires_browser`` is ``False``). ``profiles`` is actually a single
		# 1-element list wrapping the global filter object.
		all_failed: list[SearchFailure] = []

		filter_obj = profiles[0] if profiles else {}
		days_back = filter_obj.get("days_back")
		date_str = get_date_string()

		# Report the raw-feed resume state before ingestion so the run-start
		# summary covers every persistent store (raw feed, discarded, cards).
		_raw_feed_data = load_json_safe(get_raw_feed_file(date_str)) or {}
		_raw_feed_existing = sum(
			1 for job in _raw_feed_data.get("jobs", []) if job.get("job_id")
		)
		self._raw_feed_existing = _raw_feed_existing
		logger.info(
			"Loaded %d existing raw-feed jobs from %s",
			_raw_feed_existing,
			get_raw_feed_file(date_str).name,
		)

		# Cursor is date-scoped: a new day starts a fresh ingestion automatically.
		cursor = load_cursor(date_str)

		# Stage 1: download the raw feed (forward scan, re-fetches to capture
		# newer intra-day postings). Stage 2 always runs after.
		failed, advanced, _feed_complete = await self._collect_batch(
			cursor, days_back, date_str
		)
		# Persist progress so a retry resumes correctly.
		save_cursor(advanced, date_str)
		if failed:
			return failed

		# New raw jobs pulled this run = current raw-feed size minus the size
		# loaded before Stage 1 (deduped by job id, so this is genuinely new).
		_raw_feed_now = sum(
			1
			for job in (load_json_safe(get_raw_feed_file(date_str)) or {}).get(
				"jobs", []
			)
			if job.get("job_id")
		)
		logger.info(
			"%d new raw jobs added this run (feed: %d -> %d)",
			_raw_feed_now - self._raw_feed_existing,
			self._raw_feed_existing,
			_raw_feed_now,
		)

		# Stage 2: filter the saved raw feed into the job list.
		filtered, discarded, pos_counts, neg_counts = self.filter_saved_feed(
			filter_obj, date_str
		)
		self._collect_filtered(filtered, job_list, query_all_keys)

		meta = self._build_meta(
			date_str,
			filtered + discarded,
			len(filtered),
			len(discarded),
			days_back,
			pos_counts,
			neg_counts,
			advanced,
		)
		self._write_raw_feed(filtered + discarded, meta, date_str)
		self._write_discarded_feed(discarded, meta, date_str)
		logger.info(
			"Discarded feed regenerated (%d jobs) -> %s",
			len(discarded),
			get_discarded_feed_file(date_str).name,
		)
		self._last_run_meta = meta
		return all_failed

	def _collect_filtered(
		self,
		filtered: list[dict[str, Any]],
		job_list: list[dict[str, Any]],
		query_all_keys: dict[str, set[str]],
	) -> None:
		"""Rebuild ``job_list`` from the filtered feed (Stage 2 output).

		Dedup is NOT done here: the raw feed is already deduped by ``job_id``
		in Stage 1, and ``filter_saved_feed`` is a pure function of (raw feed,
		filter), so the filtered set is deterministic per run. This method
		replaces ``job_list`` with the fresh result and populates
		``query_all_keys`` (positive keyword → set of matched job IDs) for the
		``matched_terms`` block in the final output. Per-keyword aggregate counters
		are part of the shared ``meta`` block instead.
		"""
		for job in filtered:
			job_id = job.get("job_id")
			if not job_id:
				continue
			for kw in job.get("matched_keywords", []):
				query_all_keys.setdefault(kw, set()).add(job_id)

		job_list[:] = filtered

	async def retry_failed_urls(
		self,
		page,  # noqa: ARG002
		failed_entries: list[SearchFailure],
		seen_job_keys: set[str],  # noqa: ARG002
		job_list: list[dict[str, Any]],
		query_all_keys: dict[str, set[str]],
	) -> tuple[list[SearchFailure], int, int]:
		"""Retry previously failed Rio Vagas feed pages.

		Feed-based site: no browser needed. Each failed entry carries a ``page``
		number; re-fetch it (with retry/backoff), append to the raw feed file,
		then re-run Stage 2 filtering.

		Returns ``(still_failed, new, duplicates)``.
		"""
		from scripts.search_profile import load_profiles_for_site, profiles_file_for

		filter_obj = (
			load_profiles_for_site(self.name, profiles_file_for(self.name)) or [{}]
		)[0]
		date_str = get_date_string()

		cursor = load_cursor(date_str)
		still_failed: list[SearchFailure] = []
		re_fetched = False
		last_retried_page = 0

		for entry in failed_entries:
			page_number = entry.page
			if not page_number:
				still_failed.append(entry)
				continue
			logger.info("Retrying failed feed page %s", page_number)
			try:
				xml = self._fetch_feed_page(page_number)
			except Exception as error:
				logger.error(
					"Retry failed for page %s: %s", page_number, error
				)
				still_failed.append(entry)
				continue

			if not xml:
				still_failed.append(entry)
				continue

			page_items = self._parse_items(xml)
			if page_items:
				self._append_raw_feed(page_items, date_str)
				# Fold the retried page into the resume cursor (deduped by page
				# via ``visited_pages``) so captured-page counts and date
				# extremes advance on retry.
				cursor = record_batch_telemetry(cursor, page_number, page_items)
				last_retried_page = max(last_retried_page, page_number)
				re_fetched = True

		if re_fetched:
			# Persist resume progress so a subsequent run/retry resumes correctly.
			save_cursor(
				advance_cursor(cursor, last_retried_page, False), date_str
			)
			# Re-run Stage 2 so the retried page's jobs enter the filtered list.
			filtered, discarded, pos_counts, neg_counts = self.filter_saved_feed(
				filter_obj, date_str
			)
			before = len(job_list)
			self._collect_filtered(filtered, job_list, query_all_keys)
			meta = self._build_meta(
				date_str,
				filtered + discarded,
				len(filtered),
				len(discarded),
				filter_obj.get("days_back"),
				pos_counts,
				neg_counts,
				cursor,
			)
			self._write_raw_feed(filtered + discarded, meta, date_str)
			self._write_discarded_feed(discarded, meta, date_str)
			self._last_run_meta = meta
			new_jobs = len(job_list) - before
			return still_failed, new_jobs, 0

		return still_failed, 0, 0
