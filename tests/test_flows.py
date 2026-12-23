"""End-to-end hub flows without Telegram or the network: bot logic, alerts, scheduler, search,
deal discovery, store discovery, dashboard and jobs."""

from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from lo2ta.bot import logic
from lo2ta.core.models import (
    AlertKind,
    AlertLog,
    CandidateStatus,
    DealEvent,
    DealLevel,
    Listing,
    MatchStatus,
    Outbox,
    PriceObservation,
    Product,
    Role,
    Search,
    SellerType,
    Site,
    SiteCandidate,
    StockStatus,
    Task,
    TaskKind,
    TaskStatus,
    User,
    Watch,
)
from lo2ta.core.schemas import Offer
from lo2ta.hub.alerts.service import task_replies, watch_alerts
from lo2ta.hub.deals import deal_hook, evaluate, send_instant
from lo2ta.hub.discovery import probe_hook, run_discovery
from lo2ta.hub.ingest import ingest_offers
from lo2ta.hub.jobs import run_due_jobs
from lo2ta.hub.leasing.service import finish_task
from lo2ta.hub.scheduler.service import schedule_watched
from lo2ta.hub.search import search_hook
from tests import factories as f

NOW = f.NOW


def outbox(session) -> list[Outbox]:
    return session.scalars(select(Outbox).order_by(Outbox.id)).all()


def complete(session, task: Task, offers: list[Offer], hooks, now=NOW):
    """Simulate a worker returning `offers` for `task`."""
    task.status = TaskStatus.LEASED
    obs = ingest_offers(session, task, offers, None, now)
    finish_task(session, task, type("W", (), {"id": None})(), "ok", None, now)
    for hook in hooks:
        hook(session, task, obs, now)
    session.flush()
    return obs


# --- bot -------------------------------------------------------------------------------------


def test_unknown_user_is_refused(session):
    replies = logic.start(session, 999, "X")
    assert "999" in replies[0].text and "خاص" in replies[0].text


def test_admin_from_env_is_created(session, monkeypatch):
    monkeypatch.setenv("LO2TA_ADMIN_TELEGRAM_ID", "42")
    user = logic.get_user(session, 42, "Owner")
    assert user.role == Role.ADMIN and user.display_name == "Owner"


def test_add_link_then_card_then_watch_target(session):
    u = f.user(session)
    state = logic.State()
    url = "https://www.jumia.com.eg/galaxy-a16-mpg3850499.html?utm=x"
    [reply] = logic.text_message(session, u, f"شوف ده {url}", state, NOW)
    assert "جارٍ جلب" in reply.text
    task = session.scalars(select(Task)).one()
    assert task.url == url.split("?")[0] and task.priority == 100
    assert task.payload["reply_chats"] == [u.telegram_id]

    offers = [
        Offer(
            title="Samsung Galaxy A16 128GB/4GB Black",
            seller_name="Jumia",
            first_party=True,
            price_piasters=1_089_900,
            was_price_piasters=1_320_000,
        )
    ]
    complete(session, task, offers, [task_replies])
    [card] = outbox(session)
    assert "Samsung Galaxy A16" in card.text and "10,899 ج.م" in card.text
    # image, short name, store link, open-store button first, then watch
    assert '<a href="https://www.jumia.com.eg/galaxy-a16-mpg3850499.html">Jumia</a>' in card.text
    assert card.buttons[0][0]["url"].startswith("https://www.jumia.com.eg/")
    assert card.buttons[1][0]["data"].startswith("watch:")
    product = session.get(Product, task.payload["product_id"])
    assert product.brand == "samsung" and product.model == "galaxya16"
    # cross-store search queued in the other stores
    assert session.scalars(select(Search)).one().product_id == product.id

    logic.callback(session, u, f"watch:{product.id}", state, NOW)
    assert state.data["awaiting_target"]
    [r] = logic.text_message(session, u, "١٠٬٠٠٠", state, NOW)
    assert "10,000 ج.م" in r.text
    assert session.scalars(select(Watch)).one().target_price_piasters == 1_000_000
    item, nav = logic.watchlist(session, u, NOW)
    assert "10,899" in item.text and "10,000" in item.text and "Galaxy A16" in item.text
    assert item.buttons[0][0]["data"].startswith("card:") and "1 من 1" in nav.text


def test_invalid_target_price(session):
    u = f.user(session)
    state = logic.State({"awaiting_target": 1, "awaiting_since": NOW.isoformat()})
    assert "سعر صحيح" in logic.text_message(session, u, "0", state, NOW)[0].text


def test_typing_a_product_name_after_watch_prompt_searches(session):
    u = f.user(session)
    f.site(session)
    state = logic.State({"awaiting_target": 1, "awaiting_since": NOW.isoformat()})
    [r] = logic.text_message(session, u, "iphone 15", state, NOW)
    assert "جارٍ البحث" in r.text
    stale = logic.State(
        {"awaiting_target": 1, "awaiting_since": (NOW - timedelta(hours=1)).isoformat()}
    )
    [r] = logic.text_message(session, u, "15000", stale, NOW)
    assert "جارٍ البحث" in r.text and "awaiting_target" not in stale.data


def test_two_users_same_link_both_get_answers(session):
    a, b = f.user(session, tid=1), f.user(session, tid=2)
    url = "https://www.jumia.com.eg/galaxy-a16-mpg3850499.html"
    logic.text_message(session, a, url, logic.State(), NOW)
    logic.text_message(session, b, url, logic.State(), NOW)
    task = session.scalars(select(Task)).one()
    assert task.payload["reply_chats"] == [1, 2]
    complete(
        session,
        task,
        [Offer(title="Samsung Galaxy A16 128GB", first_party=True, price_piasters=1_000_000)],
        [task_replies],
    )
    assert sorted(m.chat_id for m in outbox(session) if m.html and "Galaxy A16" in m.text) == [1, 2]


def test_admin_commands(session):
    admin = f.user(session, tid=1, role=Role.ADMIN)
    member = f.user(session, tid=2)
    assert "للمسؤول" in logic.admin_command(session, member, "adduser", ["5"])[0].text
    logic.admin_command(session, admin, "adduser", ["5"])
    assert session.scalar(select(User).where(User.telegram_id == 5)).active
    logic.admin_command(session, admin, "removeuser", ["5"])
    assert not session.scalar(select(User).where(User.telegram_id == 5)).active
    assert "القاهرة" in logic.admin_command(session, admin, "zone", ["القاهرة"])[0].text
    f.site(session)
    logic.admin_command(session, admin, "trust", ["amazon.eg", "Samsung", "Store"])
    assert "Workers" not in logic.admin_command(session, admin, "status", [])[0].text


def test_settings_toggles(session):
    u = f.user(session)
    logic.callback(session, u, "cat:grocery", logic.State(), NOW)
    assert "grocery" not in u.alert_categories
    logic.callback(session, u, "shared", logic.State(), NOW)
    assert u.shared_alerts_muted
    logic.callback(session, u, "lang", logic.State(), NOW)
    assert u.language == "en"


# --- alerts ----------------------------------------------------------------------------------


def _watched(session, target=900):
    s = f.site(session)
    p = f.product(session)
    lst = f.listing(session, s, p, title=p.title)
    u = f.user(session)
    f.watch(session, u, p, target_egp=target)
    return s, p, lst, u


def test_target_alert_and_dedup(session):
    s, p, lst, u = _watched(session)
    task = Task(site_id=s.id, url=lst.url, payload={"product_id": p.id}, not_before=NOW)
    session.add(task)
    session.flush()
    o1 = f.obs(session, lst, 890)
    watch_alerts(session, task, [o1], NOW)
    assert len(outbox(session)) == 1 and "🎯" in outbox(session)[0].text
    o2 = f.obs(session, lst, 885, days_ago=-0.1)
    watch_alerts(session, task, [o2], NOW)
    assert len(outbox(session)) == 1  # <3% further drop: no repeat
    o3 = f.obs(session, lst, 850, days_ago=-0.2)
    watch_alerts(session, task, [o3], NOW)
    assert len(outbox(session)) == 2


def test_target_realerts_after_price_rose_above(session):
    s, p, lst, u = _watched(session)
    task = Task(site_id=s.id, url=lst.url, not_before=NOW)
    session.add(task)
    session.flush()
    watch_alerts(session, task, [f.obs(session, lst, 890)], NOW)
    later = NOW + timedelta(hours=5)
    f.obs(session, lst, 950, days_ago=-0.1)
    watch_alerts(session, task, [f.obs(session, lst, 895, days_ago=-0.3)], later)
    assert len(outbox(session)) == 2


def test_all_time_low_alert(session):
    s, p, lst, u = _watched(session, target=None)
    f.history_series(session, lst, [1000, 980, 990, 1000], start_days_ago=5)
    task = Task(site_id=s.id, url=lst.url, not_before=NOW)
    session.add(task)
    session.flush()
    watch_alerts(session, task, [f.obs(session, lst, 950)], NOW)
    [msg] = outbox(session)
    assert "📉" in msg.text and "980" in msg.text
    assert session.scalars(select(AlertLog)).one().kind == AlertKind.ALL_TIME_LOW


def test_out_of_stock_never_alerts(session):
    s, p, lst, u = _watched(session)
    task = Task(site_id=s.id, url=lst.url, not_before=NOW)
    session.add(task)
    session.flush()
    from lo2ta.core.models import StockStatus

    watch_alerts(session, task, [f.obs(session, lst, 100, stock=StockStatus.OUT_OF_STOCK)], NOW)
    assert outbox(session) == []


# --- scheduler -------------------------------------------------------------------------------


def test_scheduler_rechecks_only_stale_watched_pages(session):
    s, p, lst, u = _watched(session)
    f.obs(session, lst, 1000, days_ago=0.01)
    assert schedule_watched(session, NOW) == 0
    assert schedule_watched(session, NOW + timedelta(hours=3)) == 1
    assert schedule_watched(session, NOW + timedelta(hours=3)) == 0  # already queued
    unwatched = f.listing(session, s, f.product(session, title="X"), url="https://x/1")
    f.obs(session, unwatched, 5, days_ago=5)
    assert session.scalars(select(Task)).one().url == lst.url


# --- search ----------------------------------------------------------------------------------


def test_free_text_search_groups_results(session):
    u = f.user(session)
    f.site(session)
    [r] = logic.text_message(session, u, "Galaxy A56", logic.State(), NOW)
    assert "Galaxy A56" in r.text
    search = session.scalars(select(Search)).one()
    tasks = session.scalars(select(Task).where(Task.kind == TaskKind.FETCH_LISTING)).all()
    assert len(tasks) == search.tasks_total >= 3
    title = "Samsung Galaxy A56 5G 256GB 8GB RAM Graphite"
    for i, task in enumerate(tasks):
        if i == 0:
            task.status = TaskStatus.LEASED
            finish_task(session, task, type("W", (), {"id": None})(), "failed", "x", NOW)
            search_hook(session, task, [], NOW)
            continue
        offers = [
            Offer(
                url=f"https://{task.site.domain}/p{i}",
                title=title,
                price_piasters=2_500_000 - i * 10_000,
            ),
            Offer(
                url=f"https://{task.site.domain}/case{i}",
                title="Galaxy A56 case cover",
                price_piasters=10_000,
            ),
        ]
        complete(session, task, offers, [search_hook])
    assert session.get(Search, search.id).completed_at is not None
    msg = outbox(session)[-1]
    assert msg.text.startswith("🔎 Galaxy A56") and "case" not in msg.text.lower()
    assert msg.text.count("\n1.") == 1
    products = {
        lst.product_id
        for lst in session.scalars(select(Listing))
        if "case" not in lst.title.lower() and lst.product_id
    }
    assert len(products) == 1  # same product matched across stores


# --- deals -----------------------------------------------------------------------------------


def _deal_subscribers(session):
    f.user(session, tid=10)
    muted = f.user(session, tid=11)
    muted.shared_alerts_muted = True
    nogrocery = f.user(session, tid=12)
    nogrocery.alert_categories = ["grocery"]


def test_instant_deal_for_first_party_with_history(session):
    _deal_subscribers(session)
    s = f.site(session, "jumia.com.eg")
    p = f.product(session)
    lst = f.listing(session, s, p, url="https://www.jumia.com.eg/a.html")
    f.history_series(session, lst, [1000] * 15, start_days_ago=16)
    task = Task(
        site_id=s.id,
        url=lst.url,
        kind=TaskKind.FETCH_PAGE,
        payload={"deal_check": "electronics"},
        not_before=NOW,
    )
    session.add(task)
    session.flush()
    offers = [
        Offer(
            url=lst.url,
            title=p.title,
            seller_name="",
            first_party=True,
            price_piasters=70_000,
            was_price_piasters=100_000,
            stock=StockStatus.IN_STOCK,
        )
    ]
    complete(session, task, offers, [deal_hook])
    ev = session.scalars(select(DealEvent)).one()
    assert ev.level == DealLevel.INSTANT and ev.discount_pct == 30 and ev.sent_at
    msgs = outbox(session)
    assert [m.chat_id for m in msgs] == [10]
    assert "🔥" in msgs[0].text and "30%" in msgs[0].text


def test_listing_page_third_party_triggers_seller_check(session):
    s = f.site(session, "amazon.eg")
    lst = f.listing(
        session,
        s,
        None,
        url="https://www.amazon.eg/dp/B0X",
        seller_type=SellerType.THIRD_PARTY,
        title="Samsung Galaxy A56 5G 256GB",
    )
    f.history_series(session, lst, [1000] * 15, start_days_ago=16)
    task = Task(
        site_id=s.id,
        url="https://www.amazon.eg/s?deals",
        kind=TaskKind.FETCH_LISTING,
        payload={"deal_category": "electronics"},
        not_before=NOW,
    )
    session.add(task)
    session.flush()
    complete(
        session, task, [Offer(url=lst.url, title=lst.title, price_piasters=60_000)], [deal_hook]
    )
    check = session.scalars(select(Task).where(Task.url == lst.url)).one()
    assert check.payload["deal_check"] == "electronics"
    assert session.scalars(select(DealEvent)).all() == []


def test_fake_discount_is_not_a_deal(session):
    s = f.site(session)
    lst = f.listing(session, s, f.product(session))
    f.history_series(session, lst, [1000] * 15, start_days_ago=16)
    o = f.obs(session, lst, 990, was_egp=2000)
    assert evaluate(session, lst, o, "electronics", NOW) is None


def test_cross_store_deal_held_until_admin_confirms(session):
    admin = f.user(session, tid=1, role=Role.ADMIN)
    f.user(session, tid=10)
    p = f.product(session)
    jumia = f.site(session, "jumia.com.eg")
    amazon = f.site(session, "amazon.eg")
    other = f.listing(
        session, amazon, p, url="https://www.amazon.eg/dp/B0Y", match_status=MatchStatus.AUTO
    )
    f.obs(session, other, 1000, days_ago=0.5)
    lst = f.listing(
        session, jumia, p, url="https://www.jumia.com.eg/b.html", match_status=MatchStatus.AUTO
    )
    task = Task(
        site_id=jumia.id, url=lst.url, payload={"deal_check": "electronics"}, not_before=NOW
    )
    session.add(task)
    session.flush()
    complete(
        session,
        task,
        [
            Offer(
                url=lst.url,
                title=p.title,
                first_party=True,
                price_piasters=70_000,
                stock=StockStatus.IN_STOCK,
            )
        ],
        [deal_hook],
    )
    ev = session.scalars(select(DealEvent)).one()
    assert ev.level == DealLevel.HELD
    [question] = outbox(session)
    assert question.chat_id == admin.telegram_id and "same:" in question.buttons[0][0]["data"]
    logic.callback(session, admin, question.buttons[0][0]["data"], logic.State(), NOW)
    assert ev.level == DealLevel.INSTANT and ev.sent_at
    assert any(m.chat_id == 10 and "🔥" in m.text for m in outbox(session))


def test_smaller_third_party_deal_is_sent_instantly_and_marked(session):
    u = f.user(session, tid=10)
    s = f.site(session)
    lst = f.listing(
        session, s, f.product(session), seller_type=SellerType.THIRD_PARTY, seller_key="yalla tager"
    )
    ev = DealEvent(
        listing_id=lst.id,
        category="electronics",
        level=DealLevel.DIGEST,
        price_piasters=90_000,
        discount_pct=15,
        details={"kind": "below_reference"},
        created_at=NOW,
    )
    session.add(ev)
    session.flush()
    assert send_instant(session, ev, NOW) == 1 and ev.sent_at
    [msg] = outbox(session)
    assert msg.chat_id == u.telegram_id and "15%" in msg.text and "بائع خارجي" in msg.text
    # The same price is not alerted twice.
    assert send_instant(session, ev, NOW + timedelta(hours=1)) == 0


# --- store discovery -------------------------------------------------------------------------


def test_unknown_store_link_is_probed_with_generic_adapter(session, monkeypatch):
    monkeypatch.setenv("LO2TA_ADMIN_TELEGRAM_ID", "42")
    u = f.user(session)
    [r] = logic.text_message(session, u, "https://www.shop-example.eg/p/123", logic.State(), NOW)
    assert "جارٍ جلب" in r.text
    site = session.scalar(select(Site).where(Site.domain == "shop-example.eg"))
    assert site.adapter == "generic"
    task = session.scalars(select(Task)).one()
    complete(session, task, [Offer(title="Thing", price_piasters=5000)], [probe_hook, task_replies])
    cand = session.scalars(select(SiteCandidate)).one()
    assert cand.status == CandidateStatus.ADDED and site.active and cand.reported_at
    assert any("Thing" in m.text for m in outbox(session))
    assert any(m.chat_id == 42 and "shop-example.eg" in m.text for m in outbox(session))


def test_failed_probe_parks_store(session):
    s = Site(domain="bad.eg", name="bad.eg", adapter="generic", tier=2)
    session.add(s)
    session.add(SiteCandidate(domain="bad.eg", example_url="https://bad.eg/x", source="searxng"))
    session.flush()
    task = Task(
        site_id=s.id,
        url="https://bad.eg/x",
        payload={"probe_domain": "bad.eg"},
        not_before=NOW,
        attempts=1,
        status=TaskStatus.LEASED,
    )
    session.add(task)
    session.flush()
    finish_task(session, task, type("W", (), {"id": None})(), "failed", "no data", NOW)
    probe_hook(session, task, [], NOW)
    assert session.scalars(select(SiteCandidate)).one().status == CandidateStatus.PARKED
    assert not s.active


def test_searxng_discovery(session, monkeypatch):
    monkeypatch.setenv("LO2TA_SEARXNG_URL", "http://searx")
    f.site(session)

    def handler(request):
        return httpx.Response(
            200,
            json={
                "results": [
                    {"url": "https://newshop.com.eg/phone-1"},
                    {"url": "https://www.facebook.com/x"},
                    {"url": "https://www.jumia.com.eg/known.html"},
                    {"url": "https://random.com/x"},
                ]
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert run_discovery(session, NOW, client=client) == 1
    assert session.scalars(select(SiteCandidate)).one().domain == "newshop.com.eg"


# --- dashboard & jobs ------------------------------------------------------------------------


def test_dashboard_token_and_product_page(migrated_engine, monkeypatch):
    from fastapi import FastAPI

    from lo2ta.core.db import make_session_factory
    from lo2ta.hub.dashboard import make_token, mount_dashboard, read_token

    monkeypatch.setenv("LO2TA_SECRET", "s3cret")
    factory = make_session_factory(migrated_engine)
    with factory() as session:
        u = f.user(session)
        s = f.site(session)
        p = f.product(session)
        lst = f.listing(session, s, p)
        f.history_series(session, lst, [1000, 950, 980], start_days_ago=3)
        session.commit()
        token = make_token(session, u.id, NOW)
        assert read_token(session, token, NOW) == u.id
        assert read_token(session, token, NOW + timedelta(days=2)) is None
        assert read_token(session, token[:-2] + "xx", NOW) is None
        pid = p.id
    app = FastAPI()
    mount_dashboard(app, factory, clock=lambda: NOW)
    client = TestClient(app)
    resp = client.get(f"/d/{token}/p/{pid}")
    assert resp.status_code == 200 and "<svg" in resp.text and 'dir="rtl"' in resp.text
    assert client.get(f"/d/{token}").status_code == 200
    assert client.get(f"/d/{token}/stores").status_code == 200
    assert client.get("/d/bad.token.x").status_code == 403


def test_jobs_run_once_per_interval_and_no_daily_digest(session):
    ran = run_due_jobs(session, NOW)
    assert {"schedule_watched", "deal_scan", "cleanup"} <= set(ran) and "digest" not in ran
    assert run_due_jobs(session, NOW + timedelta(minutes=1)) == []
    assert "digest" not in run_due_jobs(session, NOW + timedelta(hours=6, minutes=5))
    assert session.scalars(select(Task).where(Task.kind == TaskKind.FETCH_LISTING)).first()


@pytest.mark.parametrize("text", ["18500", "18,500", "١٨٥٠٠", "EGP 18,500.00"])
def test_parse_price(text):
    assert logic.parse_price(text) == 1_850_000


def test_history_reply_gives_advice(session):
    from lo2ta.hub.history import history_reply

    u = f.user(session)
    s = f.site(session)
    p = f.product(session)
    lst = f.listing(session, s, p)
    f.history_series(session, lst, [1000, 1000, 1000, 900], start_days_ago=3)
    [r] = history_reply(session, u, p.id, NOW)
    assert "اشترِ الآن" in r.text and "30 يومًا" in r.text


def test_observation_count_sanity(session):
    assert session.scalars(select(PriceObservation)).all() == []


def test_same_product_from_two_store_links_is_one_product(session):
    u = f.user(session)
    state = logic.State()
    hooks = [task_replies]
    logic.text_message(session, u, "https://www.amazon.eg/dp/B0DZHP3Q8M", state, NOW)
    logic.text_message(
        session, u, "https://www.noon.com/egypt-en/galaxy-a56/N70158930V/p/", state, NOW
    )
    t1, t2 = session.scalars(select(Task).where(Task.priority == 100).order_by(Task.id)).all()
    complete(
        session,
        t1,
        [
            Offer(
                title="Samsung Galaxy A56 5G, 256GB Storage, 8GB RAM, Awesome Graphite",
                seller_name="Amazon.eg",
                first_party=True,
                price_piasters=2_530_000,
            )
        ],
        hooks,
    )
    complete(
        session,
        t2,
        [
            Offer(
                title="Galaxy A56 5G Dual SIM Awesome Graphite 8GB RAM 256GB - Middle East Version",
                seller_name="noon",
                first_party=True,
                price_piasters=2_485_500,
            )
        ],
        hooks,
    )
    assert t1.payload["product_id"] == t2.payload["product_id"]
    # Region stated on one side only ("Middle East Version") is not a conflict: no question.
    assert not any(
        m.buttons and "same:" in m.buttons[0][0].get("data", "") for m in outbox(session)
    )
    product = session.get(Product, t1.payload["product_id"])
    from lo2ta.hub.cards import render_product_card

    card, _ = render_product_card(session, product, "ar", NOW)
    assert card.index(">noon</a>") < card.index(">Amazon Egypt</a>")  # cheapest first


def test_card_shows_one_row_per_store_page(session):
    from lo2ta.hub.cards import product_rows

    s = f.site(session, "amazon.eg")
    p = f.product(session)
    url = "https://www.amazon.eg/dp/B0DZHP3Q8M"
    from_search = f.listing(session, s, p, url=url, seller_type=SellerType.THIRD_PARTY)
    from_page = f.listing(
        session, s, p, url=url, seller_key="yalla tager", seller_type=SellerType.THIRD_PARTY
    )
    f.obs(session, from_search, 25300, days_ago=0.01)
    f.obs(session, from_page, 25300, days_ago=0.02)
    session.refresh(p)
    [row] = product_rows(session, p, NOW)
    assert row.listing.id == from_page.id


def test_ingest_drops_unsafe_urls(session):
    s = f.site(session)
    task = Task(site_id=s.id, url="https://www.jumia.com.eg/cat/", not_before=NOW)
    session.add(task)
    session.flush()
    obs = ingest_offers(
        session,
        task,
        [
            Offer(url="javascript:alert(1)", title="x", price_piasters=100),
            Offer(url="/p/2.html", title="y", price_piasters=100, image_url="javascript:x"),
        ],
        None,
        NOW,
    )
    [lst] = [session.get(Listing, o.listing_id) for o in obs]
    assert lst.url == "https://www.jumia.com.eg/p/2.html" and lst.image_url is None


def test_stale_search_is_answered(session):
    from lo2ta.hub.search import finalize_stale_searches

    u = f.user(session)
    f.site(session)
    logic.text_message(session, u, "Galaxy A56", logic.State(), NOW)
    assert finalize_stale_searches(session, NOW + timedelta(minutes=5)) == 0
    assert finalize_stale_searches(session, NOW + timedelta(minutes=25)) == 1
    assert "لا توجد نتائج" in outbox(session)[-1].text


def test_rematch_decides_clear_waiting_questions(session):
    from lo2ta.hub.matching import rematch_all

    s = f.site(session)
    black = "Honor X5c Plus 4G Dual SIM 4GB RAM 128GB Midnight Black - Middle East Version"
    p = f.product(session, title=black, brand="honor", model="honorx5c", variant={})
    f.listing(
        session, s, p, url="https://www.jumia.com.eg/0.html", match_status=MatchStatus.CONFIRMED
    )
    same = f.listing(
        session,
        s,
        p,
        url="https://www.jumia.com.eg/1.html",
        title="Honor X5c Plus Dual SIM 4G 128GB/4GB - Midnight Black",
        match_status=MatchStatus.UNCERTAIN,
    )
    cyan = f.listing(
        session,
        s,
        p,
        url="https://www.jumia.com.eg/2.html",
        title="Honor X5c Plus Dual SIM 4G 128GB/4GB - Ocean Cyan",
        match_status=MatchStatus.UNCERTAIN,
    )
    stats = rematch_all(session, NOW)
    assert stats["decided_same"] == 1 and stats["decided_different"] == 1
    assert same.match_status == MatchStatus.AUTO and same.product_id == p.id
    assert (
        cyan.product_id != p.id and session.get(Product, cyan.product_id).variant["color"] == "cyan"
    )
    assert p.model == "honorx5cplus"
    assert "rematch" in run_due_jobs(session, NOW) and "rematch" not in run_due_jobs(session, NOW)


def test_stale_search_check_reads_the_task_table_once_however_many_searches(session):
    from sqlalchemy import event

    from lo2ta.hub.search import finalize_stale_searches

    f.site(session)
    for tid in range(1, 6):
        logic.text_message(session, f.user(session, tid=tid), f"Galaxy A{tid}", logic.State(), NOW)
    session.flush()
    reads = []

    def count(conn, cursor, statement, *args):
        if statement.lstrip().upper().startswith("SELECT") and "FROM tasks" in statement:
            reads.append(statement)

    engine = session.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        assert finalize_stale_searches(session, NOW + timedelta(minutes=5)) == 0
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert len(reads) == 1
    assert finalize_stale_searches(session, NOW + timedelta(minutes=25)) == 5
