from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from lo2ta.core.db import make_session_factory
from lo2ta.core.models import Listing, PriceObservation, SellerType, Site, Task, TaskStatus, Worker
from lo2ta.hub.api.app import create_app, hash_token
from lo2ta.hub.leasing.service import MAX_ATTEMPTS


class Clock:
    def __init__(self):
        self.now = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)

    def __call__(self):
        return self.now

    def advance(self, **kw):
        self.now += timedelta(**kw)


@pytest.fixture
def env(migrated_engine):
    factory = make_session_factory(migrated_engine)
    clock = Clock()
    app = create_app(factory, clock=clock)
    with factory() as s:
        s.add_all(
            [
                Worker(name="mac", token_hash=hash_token("mac"), capabilities=["residential"]),
                Worker(name="cloud", token_hash=hash_token("cloud"), capabilities=["browser"]),
                Worker(name="gh", token_hash=hash_token("gh"), capabilities=[]),
                Site(
                    domain="amazon.eg",
                    name="Amazon",
                    adapter="amazon_eg",
                    needs_residential_ip=True,
                ),
                Site(domain="jumia.com.eg", name="Jumia", adapter="jumia"),
                Site(domain="noon.com", name="Noon", adapter="noon", needs_browser=True),
            ]
        )
        s.commit()
    return TestClient(app), factory, clock


def add_task(factory, domain, url, clock, **kw):
    with factory() as s:
        site = s.scalar(select(Site).where(Site.domain == domain))
        task = Task(site_id=site.id, url=url, not_before=clock.now, created_at=clock.now, **kw)
        s.add(task)
        s.commit()
        return task.id


def lease(client, token):
    return client.post("/tasks/lease", json={}, headers={"Authorization": f"Bearer {token}"})


def report(client, token, task_id, **body):
    return client.post(
        f"/tasks/{task_id}/result", json=body, headers={"Authorization": f"Bearer {token}"}
    )


def test_rejects_missing_or_bad_token(env):
    client, *_ = env
    assert client.post("/tasks/lease", json={}).status_code == 401
    assert lease(client, "nope").status_code == 401


def test_empty_queue_returns_204(env):
    client, *_ = env
    assert lease(client, "gh").status_code == 204


def test_routing_by_capability(env):
    client, factory, clock = env
    noon = add_task(factory, "noon.com", "https://noon.com/p/1", clock)
    assert lease(client, "gh").status_code == 204  # gh has no browser
    resp = lease(client, "cloud")
    assert resp.status_code == 200 and resp.json()["id"] == noon


def test_residential_task_falls_back_after_delay(env):
    client, factory, clock = env
    task_id = add_task(factory, "amazon.eg", "https://amazon.eg/dp/1", clock)
    assert lease(client, "gh").status_code == 204
    clock.advance(hours=3, seconds=1)
    resp = lease(client, "gh")
    assert resp.status_code == 200 and resp.json()["id"] == task_id


def test_residential_worker_gets_it_immediately(env):
    client, factory, clock = env
    task_id = add_task(factory, "amazon.eg", "https://amazon.eg/dp/1", clock)
    assert lease(client, "mac").json()["id"] == task_id
    assert lease(client, "mac").status_code == 204  # already leased


def test_ok_result_stores_listing_and_observation(env):
    client, factory, clock = env
    task_id = add_task(factory, "jumia.com.eg", "https://jumia.com.eg/x.html", clock)
    lease(client, "gh")
    offers = [
        {
            "title": "Phone",
            "price_piasters": 1_000_000,
            "was_price_piasters": 1_200_000,
            "first_party": True,
        },
        {"seller_name": "Shop  X", "first_party": False, "price_piasters": 950_000},
    ]
    assert report(client, "gh", task_id, outcome="ok", offers=offers).status_code == 204
    with factory() as s:
        assert s.get(Task, task_id).status == TaskStatus.DONE
        listings = s.scalars(select(Listing).order_by(Listing.id)).all()
        assert [(lst.seller_key, lst.seller_type) for lst in listings] == [
            ("", SellerType.FIRST_PARTY),
            ("shop x", SellerType.THIRD_PARTY),
        ]
        assert len(s.scalars(select(PriceObservation)).all()) == 2
        assert s.scalar(select(Site).where(Site.domain == "jumia.com.eg")).last_success_at


def test_result_from_wrong_worker_is_rejected(env):
    client, factory, clock = env
    task_id = add_task(factory, "jumia.com.eg", "https://jumia.com.eg/x.html", clock)
    lease(client, "gh")
    assert report(client, "cloud", task_id, outcome="ok").status_code == 409


def test_failure_goes_to_another_worker_first(env):
    client, factory, clock = env
    task_id = add_task(factory, "jumia.com.eg", "https://jumia.com.eg/x.html", clock)
    lease(client, "gh")
    report(client, "gh", task_id, outcome="blocked", error="captcha")
    clock.advance(minutes=16)  # past the first (blocked) backoff of 15 min
    assert lease(client, "gh").status_code == 204  # same worker must wait
    assert lease(client, "mac").json()["id"] == task_id
    with factory() as s:
        site = s.scalar(select(Site).where(Site.domain == "jumia.com.eg"))
        assert site.consecutive_failures == 1


def test_expired_lease_is_requeued(env):
    client, factory, clock = env
    task_id = add_task(factory, "jumia.com.eg", "https://jumia.com.eg/x.html", clock)
    lease(client, "gh")
    clock.advance(minutes=11)  # lease is 10 min
    lease(client, "mac")  # triggers requeue; task backs off so not leased yet
    with factory() as s:
        task = s.get(Task, task_id)
        assert task.status == TaskStatus.PENDING and task.attempts == 1
    clock.advance(minutes=6)
    assert lease(client, "mac").json()["id"] == task_id


def test_task_fails_permanently_after_max_attempts(env):
    client, factory, clock = env
    task_id = add_task(factory, "jumia.com.eg", "https://jumia.com.eg/x.html", clock)
    for _ in range(MAX_ATTEMPTS):
        clock.advance(hours=7)
        resp = lease(client, "gh")
        assert resp.json()["id"] == task_id
        report(client, "gh", task_id, outcome="failed", error="boom")
    with factory() as s:
        assert s.get(Task, task_id).status == TaskStatus.FAILED


def test_browser_tasks_do_not_starve_other_workers(env):
    client, factory, clock = env
    for i in range(250):
        add_task(factory, "noon.com", f"https://noon.com/p/{i}", clock, priority=5)
    jumia = add_task(factory, "jumia.com.eg", "https://jumia.com.eg/x.html", clock)
    assert lease(client, "gh").json()["id"] == jumia
