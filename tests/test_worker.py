from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from lo2ta.adapters.base import BlockedError
from lo2ta.core.db import make_session_factory
from lo2ta.core.models import Listing, PriceObservation, Site, Task, TaskKind, TaskStatus, Worker
from lo2ta.hub.api.app import create_app, hash_token
from lo2ta.worker.fetcher import RateLimiter
from lo2ta.worker.runner import HubClient, run_loop, run_once, usable_adapters
from tests.test_adapters import fixture

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


class FakeFetcher:
    def __init__(self, pages=None, error=None):
        self.pages = pages or {}
        self.error = error
        self.calls = []

    def get(self, url, *, browser=False, min_interval=20, wait_for=None):
        self.calls.append((url, browser, min_interval))
        if self.error:
            raise self.error
        return self.pages[url]


@pytest.fixture
def hub(migrated_engine):
    factory = make_session_factory(migrated_engine)
    with factory() as s:
        s.add(
            Worker(name="mac", token_hash=hash_token("t"), capabilities=["residential", "browser"])
        )
        s.add(Site(domain="jumia.com.eg", name="Jumia", adapter="jumia", min_request_interval_s=7))
        s.add(
            Site(
                domain="noon.com",
                name="noon",
                adapter="noon",
                needs_browser=True,
                needs_residential_ip=True,
            )
        )
        s.commit()
    client = TestClient(create_app(factory, clock=lambda: NOW))
    return HubClient("http://testserver", "t", client=client), factory


def add_task(factory, domain, url, kind=TaskKind.FETCH_PAGE):
    with factory() as s:
        site = s.scalar(select(Site).where(Site.domain == domain))
        s.add(Task(site_id=site.id, url=url, kind=kind, not_before=NOW))
        s.commit()


def test_product_task_end_to_end(hub):
    client, factory = hub
    url = "https://www.jumia.com.eg/p.html"
    add_task(factory, "jumia.com.eg", url)
    fetcher = FakeFetcher({url: fixture("jumia_product")})
    assert run_once(client, fetcher, usable_adapters(browser=False)) is False  # Jumia needs Chrome
    assert run_once(client, fetcher, usable_adapters(browser=True)) is True
    assert fetcher.calls == [(url, True, 7)]
    with factory() as s:
        assert s.scalars(select(Task)).one().status == TaskStatus.DONE
        obs = s.scalars(select(PriceObservation)).one()
        assert obs.price_piasters == 1_089_900 and obs.was_price_piasters == 1_320_000


def test_listing_task_creates_one_listing_per_product(hub):
    client, factory = hub
    url = "https://www.jumia.com.eg/mobile-phones/samsung/"
    add_task(factory, "jumia.com.eg", url, kind=TaskKind.FETCH_LISTING)
    run_once(client, FakeFetcher({url: fixture("jumia_listing")}), ["jumia"])
    with factory() as s:
        assert len(s.scalars(select(Listing)).all()) >= 20


def test_browser_sites_skipped_without_browser(hub):
    client, factory = hub
    add_task(factory, "noon.com", "https://www.noon.com/egypt-en/x/N1/p/")
    assert "noon" not in usable_adapters(browser=False)
    assert run_once(client, FakeFetcher(), usable_adapters(browser=False)) is False


def test_blocked_is_reported(hub):
    client, factory = hub
    add_task(factory, "jumia.com.eg", "https://www.jumia.com.eg/p.html")
    run_once(client, FakeFetcher(error=BlockedError("captcha")), ["jumia"])
    with factory() as s:
        task = s.scalars(select(Task)).one()
        assert task.status == TaskStatus.PENDING and "captcha" in task.last_error


def test_run_loop_stops_after_max_seconds(hub):
    client, _ = hub
    t = [0.0]
    sleeps = []

    def sleep(sec):
        sleeps.append(sec)
        t[0] += sec

    done = run_loop(
        client,
        FakeFetcher(),
        ["jumia"],
        idle_sleep=60,
        max_seconds=150,
        sleep=sleep,
        clock=lambda: t[0],
    )
    assert done == 0 and sleeps == [60, 60]


def test_run_loop_exits_at_the_first_empty_queue_when_asked(hub):
    client, _ = hub
    sleeps = []
    done = run_loop(
        client, FakeFetcher(), ["jumia"], idle_sleep=60, sleep=sleeps.append, exit_when_idle=True
    )
    assert done == 0 and sleeps == []


def test_rate_limiter_spaces_requests_per_host():
    t = [0.0]
    slept = []

    def sleep(sec):
        slept.append(sec)
        t[0] += sec

    rl = RateLimiter(sleep=sleep, clock=lambda: t[0])
    rl.wait("a", 10)
    rl.wait("b", 10)  # other host: no wait
    rl.wait("a", 10)
    assert len(slept) == 1 and 10 <= slept[0] <= 15


def test_direct_database_worker(migrated_engine):
    from lo2ta.worker.runner import DirectHub

    factory = make_session_factory(migrated_engine)
    with factory() as s:
        s.add(Worker(name="gh", token_hash=hash_token("direct"), capabilities=[]))
        s.add(Site(domain="btech.com", name="B.TECH", adapter="btech"))
        s.commit()
    add_task(factory, "btech.com", "https://www.btech.com/p.html")
    hub = DirectHub(factory, "direct", clock=lambda: NOW)
    html = '<script type="application/ld+json">{"@type":"Product","name":"TV","offers":{"price":"9999","priceCurrency":"EGP"}}</script>'
    assert run_once(hub, FakeFetcher({"https://www.btech.com/p.html": html}), ["btech"]) is True
    with factory() as s:
        assert s.scalars(select(PriceObservation)).one().price_piasters == 999_900
        assert s.scalars(select(Task)).one().status == TaskStatus.DONE
    assert run_once(hub, FakeFetcher(), ["btech"]) is False


def test_parallel_loops_keep_browser_stores_on_the_first_loop(hub, monkeypatch):
    import lo2ta.worker.runner as runner

    seen = []

    def fake_loop(client, fetcher, adapters, idle_sleep=60, max_seconds=None, exit_when_idle=False):
        seen.append(list(adapters))
        return 1

    monkeypatch.setattr(runner, "run_loop", fake_loop)
    names = usable_adapters(browser=True)
    done = runner.run_parallel(hub[0], FakeFetcher(), names, 3, idle_sleep=0, max_seconds=1)
    assert done == 3 and len(seen) == 3
    browser_names = {n for n in names if runner.get_adapter(n).needs_browser}
    assert browser_names  # e.g. Jumia, Ubuy, Raya
    full = [s for s in seen if browser_names <= set(s)]
    assert len(full) == 1 and all(not (browser_names & set(s)) for s in seen if s not in full)
