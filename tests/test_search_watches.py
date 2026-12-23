from sqlalchemy import select

from lo2ta.core.models import Outbox, Search, SearchWatch, StockStatus, Task
from lo2ta.core.schemas import Offer
from lo2ta.hub.search import search_hook
from lo2ta.hub.search_watches import check_results, run_search_watches, title_passes
from tests import factories as f
from tests.test_flows import complete

NOW = f.NOW


def _watch(session, user, **kw) -> SearchWatch:
    w = SearchWatch(
        user_id=user.id,
        name="كيبورد ميكانيكال لاسلكي",
        queries=["wireless mechanical keyboard"],
        require_any=[["mechanical"], ["wireless", "bluetooth"], ["75%", "82-key"]],
        exclude=["gaming", "redragon"],
        max_price_piasters=250_000,
        **kw,
    )
    session.add(w)
    session.flush()
    return w


def _outbox(session):
    return session.scalars(select(Outbox).order_by(Outbox.id)).all()


def test_title_rules():
    w = SearchWatch(
        require_any=[["mechanical"], ["wireless"], ["75%"]], exclude=["gaming"], queries=[]
    )
    assert title_passes(w, "LF82 Wireless Mechanical Keyboard 75% Black")
    assert not title_passes(w, "AULA Wireless Mechanical Gaming Keyboard 75%")
    assert not title_passes(w, "Wireless Mechanical Keyboard Full Size")


def test_watch_run_sends_matching_results_under_the_limit_once(session):
    u = f.user(session, tid=10)
    w = _watch(session, u)
    f.site(session)
    assert run_search_watches(session, NOW) == 1
    search = session.scalars(select(Search)).one()
    assert search.watch_id == w.id and search.chat_id is None and w.last_run_at == NOW
    task = next(t for t in session.scalars(select(Task)) if t.payload.get("search_id") == search.id)
    offers = [
        Offer(
            url="https://x.eg/1",
            title="LF82 Wireless Mechanical Keyboard 75%",
            price_piasters=179_900,
            stock=StockStatus.IN_STOCK,
        ),
        Offer(
            url="https://x.eg/2",
            title="Redragon Wireless Mechanical Gaming Keyboard 75%",
            price_piasters=150_000,
        ),
        Offer(
            url="https://x.eg/3",
            title="AULA F75 Wireless Mechanical Keyboard 75%",
            price_piasters=317_700,
        ),
    ]
    complete(session, task, offers, [search_hook])
    [msg] = _outbox(session)
    assert msg.chat_id == 10 and msg.html
    assert "متابعة: كيبورد ميكانيكال لاسلكي" in msg.text and "أقل من حدك" in msg.text
    assert "1,799" in msg.text
    # The same offer at the same price is not sent again.
    search2 = Search(query="q", chat_id=None, watch_id=w.id, created_at=NOW)
    session.add(search2)
    session.flush()
    assert check_results(session, search2, search.listing_ids, NOW) == 0


def test_real_discount_above_the_limit_is_sent(session):
    u = f.user(session, tid=10)
    w = _watch(session, u)
    s = f.site(session)
    lst = f.listing(session, s, None, title="Keychron K2 Wireless Mechanical Keyboard 75%")
    f.history_series(session, lst, [4000] * 15, start_days_ago=16)
    f.obs(session, lst, 3000)
    search = Search(query="q", chat_id=None, watch_id=w.id, created_at=NOW)
    session.add(search)
    session.flush()
    assert check_results(session, search, [lst.id], NOW) == 1
    [msg] = _outbox(session)
    assert "25%" in msg.text and "أقل من حدك" not in msg.text


def test_inactive_watch_sends_nothing(session):
    u = f.user(session, tid=10)
    w = _watch(session, u, active=False)
    s = f.site(session)
    lst = f.listing(session, s, None, title="LF82 Wireless Mechanical Keyboard 75%")
    f.obs(session, lst, 1500)
    search = Search(query="q", chat_id=None, watch_id=w.id, created_at=NOW)
    session.add(search)
    session.flush()
    assert check_results(session, search, [lst.id], NOW) == 0
    assert run_search_watches(session, NOW) == 0


def test_results_below_the_minimum_price_are_skipped(session):
    u = f.user(session, tid=10)
    w = _watch(session, u, min_price_piasters=60_000)
    s = f.site(session)
    lst = f.listing(session, s, None, title="LF82 Wireless Mechanical Keyboard 75%")
    f.obs(session, lst, 450)
    search = Search(query="q", chat_id=None, watch_id=w.id, created_at=NOW)
    session.add(search)
    session.flush()
    assert check_results(session, search, [lst.id], NOW) == 0


def test_watch_search_waits_for_store_retries_instead_of_timing_out(session):
    from datetime import timedelta

    from lo2ta.core.models import TaskStatus
    from lo2ta.hub.search import finalize_stale_searches

    u = f.user(session, tid=10)
    _watch(session, u)
    f.site(session)
    run_search_watches(session, NOW)
    search = session.scalars(select(Search)).one()
    task = next(t for t in session.scalars(select(Task)) if t.payload.get("search_id") == search.id)
    task.status = TaskStatus.PENDING  # a failed fetch that will be retried
    search_hook(session, task, [], NOW)
    assert task.status == TaskStatus.PENDING and search.tasks_done == 0
    assert finalize_stale_searches(session, NOW + timedelta(minutes=30)) == 0
    assert finalize_stale_searches(session, NOW + timedelta(hours=12)) == 1


def test_watch_searches_queue_below_a_persons_search(session):
    from lo2ta.hub.search import SEARCH_PRIORITY, start_search
    from lo2ta.hub.search_watches import WATCH_SEARCH_PRIORITY

    u = f.user(session, tid=11)
    _watch(session, u)
    f.site(session)
    run_search_watches(session, NOW)
    start_search(session, u, "rapoo mt760", NOW)
    by_search = {}
    for task in session.scalars(select(Task)):
        search = session.get(Search, task.payload["search_id"])
        by_search.setdefault(search.watch_id is not None, set()).add(task.priority)
    assert by_search == {True: {WATCH_SEARCH_PRIORITY}, False: {SEARCH_PRIORITY}}
    assert WATCH_SEARCH_PRIORITY < 10 < SEARCH_PRIORITY  # below watched-product checks too


def test_unknown_stock_is_confirmed_on_the_product_page_first(session):
    """A search page that shows no stock: the product page is read first, and the message goes
    out only if it says the item can be bought now (never pre-order / out of stock)."""
    from lo2ta.hub.search_watches import stock_check_hook

    u = f.user(session, tid=12)
    w = _watch(session, u)
    f.site(session)
    run_search_watches(session, NOW)
    search = session.scalars(select(Search)).one()
    task = next(t for t in session.scalars(select(Task)) if t.payload.get("search_id") == search.id)
    offer = Offer(
        url="https://x.eg/9", title="LF82 Wireless Mechanical Keyboard 75%", price_piasters=179_900
    )
    complete(session, task, [offer], [search_hook])
    assert _outbox(session) == []
    check = next(t for t in session.scalars(select(Task)) if t.payload.get("watch_check") == w.id)
    assert check.url == "https://x.eg/9" and check.kind.value == "fetch_page"

    sold_out = offer.model_copy(update={"stock": StockStatus.OUT_OF_STOCK})
    complete(session, check, [sold_out], [stock_check_hook])
    assert _outbox(session) == []

    in_stock = offer.model_copy(update={"stock": StockStatus.IN_STOCK})
    complete(session, check, [in_stock], [stock_check_hook])
    [msg] = _outbox(session)
    assert "1,799" in msg.text
