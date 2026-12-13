"""Known adapters and the sites they serve."""

from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from lo2ta.adapters.abroad import AliExpressAdapter, AmazonComAdapter
from lo2ta.adapters.amazon_eg import AmazonEgAdapter
from lo2ta.adapters.base import Adapter
from lo2ta.adapters.jumia import JumiaAdapter
from lo2ta.adapters.noon import NoonAdapter
from lo2ta.adapters.ubuy import UbuyAdapter
from lo2ta.core.models import Site

_ADAPTERS: dict[str, Adapter] = {
    cls.name: cls()
    for cls in (
        AmazonEgAdapter,
        NoonAdapter,
        JumiaAdapter,
        UbuyAdapter,
        AmazonComAdapter,
        AliExpressAdapter,
    )
}


def register(adapter: Adapter) -> None:
    _ADAPTERS[adapter.name] = adapter


def get_adapter(name: str) -> Adapter:
    if name not in _ADAPTERS:
        _load_late_adapters()
    return _ADAPTERS[name]


def all_adapters() -> dict[str, Adapter]:
    _load_late_adapters()
    return dict(_ADAPTERS)


def _load_late_adapters() -> None:
    # Imported lazily to avoid import cycles (generic adapter imports this module's helpers).
    from lo2ta.adapters import extra

    for adapter in extra.ADAPTERS:
        _ADAPTERS.setdefault(adapter.name, adapter)


def domain_of(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return host.removeprefix("www.")


def adapter_for_url(url: str) -> Adapter | None:
    host = domain_of(url)
    for adapter in all_adapters().values():
        if any(host == d.removeprefix("www.") for d in adapter.domains):
            return adapter
    return None


def seed_sites(session: Session) -> int:
    """Insert missing known sites; never changes sites the owner already edited."""
    added = 0
    for adapter in all_adapters().values():
        if getattr(adapter, "generic", False):
            continue
        domain = adapter.domains[0].removeprefix("www.")
        if session.scalar(select(Site).where(Site.domain == domain)):
            continue
        session.add(
            Site(
                domain=domain,
                name=adapter.display_name or adapter.name,
                adapter=adapter.name,
                tier=1,
                needs_browser=adapter.needs_browser,
                needs_residential_ip=adapter.needs_residential_ip,
            )
        )
        added += 1
    session.flush()
    return added
