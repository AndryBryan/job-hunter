"""Registry of supported job-board sites."""

from scripts.sites.base import BaseSite
from scripts.sites.indeed import IndeedSite
from scripts.sites.riovagas import RioVagasSite


SITES: dict[str, type[BaseSite]] = {
	"indeed": IndeedSite,
	"riovagas": RioVagasSite,
}

DEFAULT_SITE: str = "indeed"


def get_site(name: str) -> BaseSite:
	"""Return a site instance by name, raising a clear error if unknown."""
	if name not in SITES:
		available = ", ".join(sorted(SITES))
		raise ValueError(f"Unknown site '{name}'. Available sites: {available}.")
	return SITES[name]()
