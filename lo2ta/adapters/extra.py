"""Further stores. Tier-1 stores beyond Amazon/noon/Jumia start on the generic structured-data
adapter under their own name; a dedicated adapter replaces one only if the generic one fails
on it (spec §7.2: the list is finalised by checking which stores are reachable)."""

from lo2ta.adapters.base import Adapter
from lo2ta.adapters.generic import GenericAdapter


def _store(
    name: str, display: str, domain: str, search_path: str | None = None, **flags
) -> Adapter:
    cls = type(
        f"{name.title().replace('_', '')}Adapter",
        (GenericAdapter,),
        {
            "name": name,
            "display_name": display,
            "generic": False,
            "domains": (domain, f"www.{domain}"),
            "base_url": f"https://www.{domain}",
            "search_path": search_path,
            **flags,
        },
    )
    return cls()


# Search pages of these stores carry no structured data (checked 2026-12-03), so they take part
# in product links and deal scans only; cross-store search needs a dedicated adapter per store.
ADAPTERS: list[Adapter] = [
    GenericAdapter(),
    # Electronics & appliances
    _store("btech", "B.TECH", "btech.com"),
    _store("two_b", "2B", "2b.com.eg"),
    _store("raya", "Raya Shop", "rayashop.com"),
    _store("dream2000", "Dream 2000", "dream2000.com"),
    _store(
        "carrefour_eg",
        "Carrefour Egypt",
        "carrefouregypt.com",
        needs_browser=True,
        needs_residential_ip=True,
        marketplace=False,
    ),
    # Grocery
    _store("breadfast", "Breadfast", "breadfast.com"),
    _store("spinneys_eg", "Spinneys", "spinneys-egypt.com"),
    # Fashion
    _store("defacto_eg", "DeFacto", "defacto.com.eg"),
    _store("max_eg", "Max Fashion", "maxfashion.com"),
]
