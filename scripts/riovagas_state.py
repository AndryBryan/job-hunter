"""Resume cursor for Rio Vagas feed ingestion.

Rio Vagas is ingested from a public, paginated RSS feed (newest-first). To
support small-batch, resumable runs (a few pages per invocation, advancing
until fully caught up), we persist a cursor between runs.

Ingestion is scoped per calendar day: the cursor and the raw feed file
(``riovagas_feed_<date>.json``) are both keyed by date, so a new day starts a
fresh download and never silently reads a stale/empty feed from a previous day.

The cursor tracks:

* ``last_page``     — the highest feed page touched in the most recent run
                     (informational only; the actual resume anchor is
                     ``newest_posted``, not a page offset, because the feed
                     grows from the top intra-day and page numbers drift).
* ``newest_posted`` — the newest ``posted`` datetime ingested so far. Because the
                        feed is ordered newest-first by time, the next batch stops
                        as soon as it re-reaches this timestamp, making batches
                        idempotent and safe against page overlap or feed
                        reordering. Time (not the job id) is the resume anchor,
                        since a job's guid can disappear upstream.
* ``feed_complete`` — True once the most recent run reached the time-based
                     resume boundary, ``days_back`` cutoff, or end of feed.
                     *Not* a permanent "done for the day" flag — a later
                     same-day run re-opens Stage 1 to capture newer postings
                     that may have been prepended since.

The file is written atomically (temp file + rename) so a crash mid-write
cannot corrupt the cursor.
"""

from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

from scripts.config import RIOVAGAS_STATE_FILE
from scripts.logger import get_logger
from scripts.outputs import get_date_string


logger = get_logger("riovagas_state")


def get_cursor_file(date_str: str | None = None) -> Path:
	"""Return the per-day cursor file path (mirrors the raw feed file naming)."""
	return (
		RIOVAGAS_STATE_FILE.parent
		/ f".riovagas_state_{date_str or get_date_string()}.json"
	)


def _now_iso() -> str:
	"""Current local timestamp as an ISO-8601 string (aware, no microseconds)."""
	return datetime.now().astimezone().replace(microsecond=0).isoformat()


def default_cursor() -> dict[str, Any]:
	"""Return a fresh cursor at the start of ingestion."""
	return {
		"last_page": 0,
		"feed_complete": False,
		"updated_at": _now_iso(),
		"visited_pages": [],
		"captured_pages": 0,
		"oldest_posted": None,
		"newest_posted": None,
	}


def load_cursor(date_str: str | None = None) -> dict[str, Any]:
	"""Load the resume cursor for a given day, or a default if missing/corrupt."""
	from scripts.outputs import load_json_safe

	state_file = get_cursor_file(date_str)
	data = load_json_safe(state_file)
	if not data:
		if state_file.exists():
			logger.warning("Cursor file unreadable, starting fresh")
		return default_cursor()

	cursor = default_cursor()
	cursor.update({k: v for k, v in data.items() if k in cursor})
	return cursor


def _parse_posted(posted: str | None) -> datetime | None:
	"""Parse a posted datetime into a timezone-aware datetime in local time.

	Accepts both the RFC-822 ``pubDate`` shape from the feed
	(``18 Jul 2026 23:15:37`` or ``18 Jul 2026 23:15:37 GMT``) and the
	ISO-8601 shape we persist in the cursor (``2026-07-18T23:15:37-03:00``),
	so the same helper can read fresh feed items and the cursor's accumulated
	``oldest_posted``/``newest_posted``. Naive values are localized and any
	existing offset (e.g. UTC) is converted to local time, so every stored
	posting timestamp shares one consistent timezone.
	"""
	if not posted:
		return None
	parsed: datetime | None = None
	try:
		# RFC-822 pubDate (feed) — also handles the ISO fallback below.
		parsed = parsedate_to_datetime(posted)
	except (TypeError, ValueError):
		parsed = None
	if parsed is None:
		try:
			parsed = datetime.fromisoformat(posted)
		except (TypeError, ValueError):
			return None
	if parsed.tzinfo is None:
		parsed = parsed.replace(tzinfo=datetime.now().astimezone().tzinfo)
	else:
		parsed = parsed.astimezone(datetime.now().astimezone().tzinfo)
	return parsed


def record_batch_telemetry(
	cursor: dict[str, Any],
	page_number: int,
	page_items: list[dict[str, Any]],
) -> dict[str, Any]:
	"""Fold one fetched page's telemetry into the cursor (accumulates daily).

	Records the visited page number and the min/max ``posted`` datetimes seen
	so far, so the final cursor summarizes the whole-day ingestion without
	re-scanning the raw feed file.
	"""
	updated = dict(cursor)
	visited = set(updated.get("visited_pages", []))
	if page_number not in visited:
		visited.add(page_number)
		updated["captured_pages"] = updated.get("captured_pages", 0) + 1
	updated["visited_pages"] = list(visited)

	oldest = _parse_posted(updated.get("oldest_posted"))
	newest = _parse_posted(updated.get("newest_posted"))
	for job in page_items:
		posted = _parse_posted(job.get("posted"))
		if posted is None:
			continue
		if oldest is None or posted < oldest:
			oldest = posted
		if newest is None or posted > newest:
			newest = posted
	updated["oldest_posted"] = oldest.isoformat() if oldest else None
	updated["newest_posted"] = newest.isoformat() if newest else None
	return updated


def save_cursor(cursor: dict[str, Any], date_str: str | None = None) -> None:
	"""Persist the cursor atomically (temp file + atomic rename)."""
	from scripts.outputs import write_json

	state_file = get_cursor_file(date_str)
	cursor["updated_at"] = _now_iso()
	state_file.parent.mkdir(parents=True, exist_ok=True)
	temp_file = state_file.with_suffix(state_file.suffix + ".tmp")
	write_json(temp_file, cursor)
	temp_file.replace(state_file)


def advance_cursor(
	cursor: dict[str, Any],
	last_page: int,
	feed_complete: bool = False,
) -> dict[str, Any]:
	"""Return a new cursor advanced past the just-processed batch.

	The resume anchor is the newest ``posted`` datetime (accumulated in
	``newest_posted`` by :func:`record_batch_telemetry`), not a job id, because
	the feed is ordered by time and a job's guid can disappear upstream.
	"""
	updated = dict(cursor)
	updated["last_page"] = max(cursor.get("last_page", 0), last_page)
	updated["feed_complete"] = cursor.get("feed_complete", False) or feed_complete
	return updated
