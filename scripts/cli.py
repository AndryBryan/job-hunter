"""CLI entry points for job-hunter scripts.

Registered via pyproject.toml [project.scripts].
Run `pip install -e .` after changes.
"""

import nodriver

from scripts.logger import setup_logging


def search() -> None:
	setup_logging()
	from scripts.job_search import search_ids

	nodriver.loop().run_until_complete(search_ids())


def fetch() -> None:
	setup_logging()
	from scripts.job_fetch import main

	nodriver.loop().run_until_complete(main())


def rate() -> None:
	setup_logging()
	from scripts.job_rate import main

	nodriver.loop().run_until_complete(main())


def report() -> None:
	setup_logging()
	from scripts.report import main

	main()


def run_all() -> None:
	setup_logging()
	search()
	fetch()
	rate()
	report()
