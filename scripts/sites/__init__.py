"""Site package for job-hunter.

Re-exports the site registry so ``scripts.sites.registry`` and
``scripts.sites`` both expose the same interface.
"""

from scripts.sites.registry import DEFAULT_SITE, SITES, get_site


__all__ = ["DEFAULT_SITE", "SITES", "get_site"]
