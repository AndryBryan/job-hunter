"""CLI entry points for job-hunter scripts.

Registered via pyproject.toml [project.scripts].
Run `pip install -e .` after changes.
"""

import argparse

import nodriver

from scripts.logger import setup_logging
from scripts.sites.registry import DEFAULT_SITE, SITES


def _add_site(parser: argparse.ArgumentParser) -> None:
	parser.add_argument(
		"--site",
		default=DEFAULT_SITE,
		choices=sorted(SITES),
		help=f"Job board to target (default: {DEFAULT_SITE}).",
	)


def search() -> None:
	setup_logging()
	parser = argparse.ArgumentParser()
	_add_site(parser)
	args = parser.parse_args()
	from scripts.job_search import search_ids

	nodriver.loop().run_until_complete(search_ids(args.site))


def fetch() -> None:
	setup_logging()
	parser = argparse.ArgumentParser()
	_add_site(parser)
	args = parser.parse_args()
	from scripts.job_fetch import main

	nodriver.loop().run_until_complete(main(args.site))


def rate() -> None:
	setup_logging()
	parser = argparse.ArgumentParser()
	_add_site(parser)
	args = parser.parse_args()
	from scripts.job_rate import main

	nodriver.loop().run_until_complete(main(args.site))


def report() -> None:
	setup_logging()
	parser = argparse.ArgumentParser()
	_add_site(parser)
	args = parser.parse_args()
	from scripts.report import main

	main(args.site)


def run_all() -> None:
	setup_logging()
	parser = argparse.ArgumentParser()
	_add_site(parser)
	args = parser.parse_args()
	search_for = args.site
	from scripts.job_fetch import main as fetch_main
	from scripts.job_rate import main as rate_main
	from scripts.job_search import search_ids
	from scripts.report import main as report_main

	nodriver.loop().run_until_complete(search_ids(search_for))
	nodriver.loop().run_until_complete(fetch_main(search_for))
	nodriver.loop().run_until_complete(rate_main(search_for))
	report_main(search_for)
