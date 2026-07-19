"""Site abstraction contract for job-hunter.

Each supported job board implements ``BaseSite``. The orchestration in
``scripts.job_search`` (profile loading, deduplication, resume, output,
post-search filtering) is site-agnostic and delegates board-specific behavior
to the active site instance.

The contract is deliberately *capability-based*, not Indeed-shaped: a site
declares whether it needs a live browser (``requires_browser``) and how it
represents a failed search (``SearchFailure``). Browser-based sites receive a
live ``page``; feed-based sites receive ``None``. This keeps Rio Vagas from
being squeezed into Indeed's URL/query assumptions.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Literal


@dataclass
class SearchFailure:
	"""Typed descriptor for a search that failed and may be retried.

	The ``kind`` discriminator tells the orchestrator and the site's
	``retry_failed_urls`` how to interpret the payload, so a feed-based site
	(``kind="feed_page"``) is never forced into Indeed's ``{url, query}``
	URL-failure shape.

	Attributes:
		kind: ``"url"`` for a failed browser search URL, ``"feed_page"`` for a
			failed RSS feed page.
		site: Site name that produced the failure (routing on retry).
		url: The search URL that failed (browser sites only).
		profile_key: Profile the failure is attributed to (browser sites).
		query: The server-side query that produced the URL (Indeed only).
		page: The 1-based feed page number that failed (Rio Vagas only).
	"""

	kind: Literal["url", "feed_page"]
	site: str
	url: str | None = None
	profile_key: str | None = None
	query: str | None = None
	page: int | None = None


class BaseSite(ABC):
	"""Contract implemented by every supported job board."""

	name: str

	# Set by the orchestrator from the browser session before ``search`` /
	# ``retry_failed_urls`` (browser sites only). Defaults to ``False`` so
	# feed-based sites that never authenticate remain well-typed.
	_is_logged_in: bool = False

	@property
	def last_run_meta(self) -> dict[str, Any]:
		"""Telemetry from the most recent completed run (site-specific).

		Consumed by the orchestrator to attach a ``meta`` block to the
		output. Empty until a run has produced telemetry. Subclasses override
		this to surface their own run statistics (e.g. Rio Vagas' Stage 2
		kept/discarded counts).
		"""
		return getattr(self, "_last_run_meta", {})

	@property
	@abstractmethod
	def requires_browser(self) -> bool:
		"""Whether the search/fetch pipeline needs a live browser session.

		``True`` for browser-driven boards (Indeed); ``False`` for public,
		feed-based boards (Rio Vagas) that are ingested over HTTP with no
		browser. The orchestrator opens a ``browser_session`` only when this
		is ``True``.
		"""

	@property
	@abstractmethod
	def auth_strategy(self) -> Any:
		"""Optional login callable ``(browser, page) -> page``. ``None`` for public sites."""

	@property
	@abstractmethod
	def base_url(self) -> str:
		"""Homepage / base URL used to open the browser session."""

	@abstractmethod
	async def search(
		self,
		page,
		profiles: list[dict[str, Any]],
		seen_job_keys: set[str],
		job_list: list[dict[str, Any]],
		jobs_per_profile: dict[str, dict[str, int]],
		query_all_keys: dict[str, set[str]],
	) -> list[SearchFailure]:
		"""Run the full search across the given profiles.

		Args:
			page: Live browser page when ``requires_browser`` is ``True``,
				otherwise ``None`` (feed-based sites ignore it).
			profiles: Validated, site-specific search profiles.
			seen_job_keys: Mutable set of already-collected job ids (dedup).
			job_list: Mutable list of collected job entries (shared across sites).
			jobs_per_profile: Mutable per-profile statistics mapping.
			query_all_keys: Mutable mapping of search term -> set of job ids.

		Returns:
			List of :class:`SearchFailure` descriptors for retry mode.
		"""

	@abstractmethod
	async def retry_failed_urls(
		self,
		page,
		failed_entries: list[SearchFailure],
		seen_job_keys: set[str],
		job_list: list[dict[str, Any]],
		query_all_keys: dict[str, set[str]],
	) -> tuple[list[SearchFailure], int, int]:
		"""Retry previously failed searches.

		Args:
			page: Live browser page when ``requires_browser`` is ``True``,
				otherwise ``None``.
			failed_entries: :class:`SearchFailure` descriptors from a prior run.
			seen_job_keys: Mutable set of already-collected job ids (dedup).
			job_list: Mutable list of collected job entries (shared across sites).
			query_all_keys: Mutable mapping of search term -> set of job ids.

		Returns:
			Tuple of (still-failed descriptors, new jobs, duplicate jobs).
		"""

	@property
	def applies_post_filters(self) -> bool:
		"""Whether the orchestrator should hand the collected jobs to this
		site for a site-owned post-search filtering pass.

		``True`` for boards that carry fields the global crawler cannot
		interpret generically (Indeed keeps a ``job_type`` whitelist and a
		title blacklist defined in its own profile file). ``False`` for boards
		that already perform their own complete, self-contained filtering during
		collection (Rio Vagas applies its ``positive_keywords`` /
		``negative_keywords`` feed filter in ``filter_saved_feed`` and emits no
		``job_type``), so a second pass would be redundant or harmful.
		"""
		return False

	def apply_post_filters(
		self,
		job_list: list[dict[str, Any]],
	) -> tuple[list[dict[str, Any]], int, int]:
		"""Apply this site's owned post-search filters.

		Only invoked by the orchestrator when :attr:`applies_post_filters` is
		``True``. Returns ``(filtered_jobs, titles_removed, job_types_removed)``
		so the orchestrator can record per-site stats. The default (no-op)
		returns the list unchanged with zero removals.
		"""
		return job_list, 0, 0

	@abstractmethod
	def build_job_url(self, job_id: str) -> str:
		"""Build a canonical job detail URL from a job id."""

	@abstractmethod
	def parse_job_details(self, html: str) -> dict[str, Any] | None:
		"""Extract detail fields (e.g. description) from a job page.

		Returns ``None`` when the site does not scrape details (the search
		payload already carries everything needed). Implementations that do
		scrape should return a dict merged into the job entry.
		"""

	@property
	@abstractmethod
	def job_id_field(self) -> str:
		"""Name of the field holding the stable job id in job entries (e.g. ``"jk"``)."""

	@property
	@abstractmethod
	def fetches_details(self) -> bool:
		"""Whether the site requires a browser to scrape full job descriptions.

		``True`` for sites that need a detail-page visit to obtain the full
		text (e.g. Indeed, whose description lives behind ``viewjob?jk=``, and
		Rio Vagas, whose feed description is truncated and must be expanded by
		scraping the detail page); ``False`` only for sites that already carry
		the complete description in the search payload.
		"""
