"""Cross-store search (spec §7.6, plan phase 2).

Two modes, one mechanism (a FETCH_LISTING task per store search page):
- a user types a product name → results grouped by matched product, cheapest first;
- after a product link is added → other stores are searched for the same product and the
  user gets an updated card with every store's price.
"""

import re
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from lo2ta.adapters.registry import all_adapters, seed_sites
from lo2ta.core.i18n import fmt_price, t
from lo2ta.core.models import (
    Listing,
    PriceObservation,
    Product,
    Search,
    Site,
    StockStatus,
    Task,
    TaskKind,
    TaskStatus,
    User,
)
from lo2ta.core.pricing import effective_price
from lo2ta.hub.cards import enqueue, enqueue_reply, is_import_store, product_card, user_watch
from lo2ta.hub.matching import attach_listing, extract_identity, is_accessory
from lo2ta.hub.scheduler.service import enqueue_page

SEARCH_PRIORITY = 90
MAX_RESULTS_PER_STORE = 12
MAX_GROUPS = 8
CROSS_CHECK_EVERY = timedelta(days=3)


def _search_sites(session: Session) -> list[tuple[Site, object]]:
    seed_sites(session)
    adapters = all_adapters()
    out = []
    for site in session.scalars(select(Site).where(Site.active.is_(True))):
        adapter = adapters.get(site.adapter)
        if adapter is not None and adapter.search_url("x"):
            out.append((site, adapter))
    return out


class SearchBatch:
    """Many searches in one run (search watches: ~3,000 store searches): the stores and the open
    search-page tasks are read once, and new tasks are written together, instead of ~80 queries
    per search. Same result as `enqueue_page` per store, which a remote database made take
    over 9 minutes."""

    def __init__(self, session: Session):
        self.sites = _search_sites(session)
        site_ids = [site.id for site, _ in self.sites]
        self.open = (
            set(
                session.execute(
                    select(Task.site_id, Task.url).where(
                        Task.site_id.in_(site_ids),
                        Task.kind == TaskKind.FETCH_LISTING,
                        Task.status.in_([TaskStatus.PENDING, TaskStatus.LEASED]),
                    )
                ).all()
            )
            if site_ids
            else set()
        )

    def add_tasks(
        self, session: Session, search: Search, query: str, now: datetime, priority: int
    ) -> Search | None:
        for site, adapter in self.sites:
            url = adapter.search_url(query)
            if (site.id, url) in self.open:
                continue
            self.open.add((site.id, url))
            session.add(
                Task(
                    site_id=site.id,
                    url=url,
                    kind=TaskKind.FETCH_LISTING,
                    payload={"search_id": search.id},
                    priority=priority,
                    not_before=now,
                    created_at=now,
                )
            )
            search.tasks_total += 1
        return search if search.tasks_total else None


def _create(
    session: Session,
    query: str,
    chat_id: int | None,
    product_id: int | None,
    now: datetime,
    priority: int = SEARCH_PRIORITY,
    batch: "SearchBatch | None" = None,
) -> Search | None:
    search = Search(query=query[:300], chat_id=chat_id, product_id=product_id, created_at=now)
    session.add(search)
    session.flush()
    if batch is not None:
        return batch.add_tasks(session, search, query, now, priority)
    for site, adapter in _search_sites(session):
        task = enqueue_page(
            session,
            site.id,
            adapter.search_url(query),
            now,
            kind=TaskKind.FETCH_LISTING,
            payload={"search_id": search.id},
            priority=priority,
        )
        if task is not None:
            search.tasks_total += 1
    return search if search.tasks_total else None


def start_search(session: Session, user: User, query: str, now: datetime):
    from lo2ta.bot.logic import Reply

    if _create(session, query, user.telegram_id, None, now) is None:
        return [Reply(t("no_results", user.language, query=query))]
    return [Reply(t("searching", user.language, query=query))]


def cross_store_query(product: Product) -> str | None:
    """Readable query for store search boxes, e.g. "samsung galaxy a56 5g 256gb"."""
    if not product.brand or not product.model:
        return None
    ident = extract_identity(product.title or "", product.brand)
    model_text = ident.extra.get("model_text") if ident.model == product.model else None
    parts = [product.brand] if not (model_text or "").lower().startswith(product.brand) else []
    parts.append(model_text or product.model)
    storage = (product.variant or {}).get("storage")
    if storage:
        parts.append(storage)
    return " ".join(parts)


def start_cross_search(
    session: Session, product: Product, chat_id: int | None, now: datetime
) -> Search | None:
    if product.cross_checked_at and now - product.cross_checked_at < CROSS_CHECK_EVERY:
        return None
    query = cross_store_query(product)
    if query is None:
        return None
    product.cross_checked_at = now
    return _create(session, query, chat_id, product.id, now)


def _tokens(text: str) -> set[str]:
    text = re.sub(r"(\d+)\s+(gb|tb|g|kg|ml|l)\b", r"\1\2", text.lower())
    return {w for w in re.split(r"[^\w+]+", text) if w}


def _relevant(query: str, title: str) -> bool:
    """Every query word appears as a word in the title (so "16" never matches "160"), and
    accessories are dropped unless the query asks for one."""
    q, words = _tokens(query), _tokens(title)
    if is_accessory(title) and not is_accessory(query):
        return False
    if not q <= words:
        return False
    # "iPhone 17 Pro" must not return "iPhone 17 Pro Max": compare model families when known.
    qm, tm = extract_identity(query).model, extract_identity(title).model
    return not (qm and tm and qm != tm)


def search_hook(
    session: Session, task: Task, observations: list[PriceObservation], now: datetime
) -> None:
    search_id = (task.payload or {}).get("search_id")
    if not search_id:
        return
    search = session.get(Search, search_id)
    if search is None or search.completed_at:
        return
    if task.status != TaskStatus.DONE:
        if search.watch_id and task.status == TaskStatus.PENDING:
            return  # a search watch can wait: the store is retried later as usual
        # Searches are time-sensitive: a store that fails is skipped, not retried for hours.
        task.status = TaskStatus.FAILED
    search.tasks_done += 1
    kept = []
    limit = MAX_RESULTS_PER_STORE
    if search.watch_id:
        from lo2ta.hub.search_watches import RESULTS_PER_STORE

        limit = RESULTS_PER_STORE
    for obs in observations[: limit * 3]:
        listing = session.get(Listing, obs.listing_id)
        if not _relevant(search.query, listing.title):
            continue
        attach_listing(
            session, listing, ask_chat=search.chat_id, prefer_product_id=search.product_id
        )
        kept.append(listing.id)
        if len(kept) >= limit:
            break
    search.listing_ids = [*search.listing_ids, *kept]
    if search.watch_id:
        from lo2ta.hub.search_watches import check_results

        check_results(session, search, kept, now)
    if search.tasks_done >= search.tasks_total:
        complete_search(session, search, now)


def complete_search(session: Session, search: Search, now: datetime) -> None:
    search.completed_at = now
    if search.chat_id is None:
        return
    user = session.scalar(select(User).where(User.telegram_id == search.chat_id))
    lang = user.language if user else "ar"
    if search.product_id is not None:
        product = session.get(Product, search.product_id)
        session.refresh(product)
        card = product_card(session, product, lang, now, user_watch(session, user, product.id))
        enqueue_reply(session, search.chat_id, card)
        return
    groups: dict[int, list[tuple[Listing, int]]] = {}
    for lid in search.listing_ids:
        listing = session.get(Listing, lid)
        if listing is None or listing.product_id is None:
            continue
        obs = session.scalar(
            select(PriceObservation)
            .where(PriceObservation.listing_id == lid)
            .order_by(PriceObservation.observed_at.desc())
            .limit(1)
        )
        if obs is None or obs.stock == StockStatus.OUT_OF_STOCK:
            continue
        groups.setdefault(listing.product_id, []).append((listing, effective_price(obs)))
    for product_id, items in list(groups.items()):
        # Import stores only when their estimated final price beats the others (2026-12-14).
        local = [p for lst, p in items if not is_import_store(lst)]
        kept = [
            (lst, p) for lst, p in items if not is_import_store(lst) or (local and p < min(local))
        ]
        if kept:
            groups[product_id] = kept
        else:
            del groups[product_id]
    if not groups:
        enqueue(session, search.chat_id, t("no_results", lang, query=search.query))
        return
    ranked = sorted(
        groups.items(),
        key=lambda kv: (-len({lst.site_id for lst, _ in kv[1]}), min(p for _, p in kv[1])),
    )[:MAX_GROUPS]
    lines = [f"🔎 {search.query}", ""]
    buttons = []
    for n, (product_id, items) in enumerate(ranked, 1):
        product = session.get(Product, product_id)
        items.sort(key=lambda x: x[1])
        title = product.title or items[0][0].title
        stores = " · ".join(f"{lst.site.name} {fmt_price(p, lang)}" for lst, p in items[:4])
        lines.append(f"{n}. {title[:110]}\n   {stores}")
        buttons.append([{"text": f"#{n}", "data": f"pick:{items[0][0].id}"}])
    rows = [buttons[i : i + 4] for i in range(0, len(buttons), 4)]
    enqueue(session, search.chat_id, "\n".join(lines), [[b[0] for b in row] for row in rows])


def pick_result(session: Session, user: User, listing_id: int, now: datetime):
    """User picked a search result: open its full card (fetches the product page for sellers)."""
    from lo2ta.bot.logic import request_page

    listing = session.get(Listing, listing_id)
    if listing is None or listing.product_id is None:
        return []
    product = session.get(Product, listing.product_id)
    card = product_card(session, product, user.language, now, user_watch(session, user, product.id))
    request_page(session, listing.site_id, listing.url, product.id, user.telegram_id, now)
    return [card]


def link_followup(session: Session, product: Product, chat_id: int | None, now: datetime) -> None:
    """After a link is fetched: fill product identity and search other stores."""
    listing = next((lst for lst in product.listings if lst.title), None)
    if listing is None:
        return
    if not product.match_key:
        from lo2ta.hub.matching import apply_identity, category_of

        apply_identity(
            product,
            extract_identity(listing.title),
            listing.title,
            category_of(None, listing.title),
        )
    start_cross_search(session, product, chat_id, now)


SEARCH_TIMEOUT = timedelta(minutes=20)
# Search watches are not waited on by anyone: give their store tasks until the next run.
WATCH_SEARCH_TIMEOUT = timedelta(hours=11)


def finalize_stale_searches(session: Session, now: datetime) -> int:
    """Answer searches whose store tasks are all finished, or that waited too long (a lease that
    expired never reaches the search hook)."""
    searches = session.scalars(select(Search).where(Search.completed_at.is_(None))).all()
    if not searches:
        return 0
    # One read of the open tasks for every search, ids only: reading them all once per search
    # returned ~150,000 rows a pass and used up the database's transfer quota.
    search_id = Task.payload["search_id"].as_integer()
    open_ids: dict[int, list[int]] = {}
    for task_id, sid in session.execute(
        select(Task.id, search_id).where(
            Task.status.in_([TaskStatus.PENDING, TaskStatus.LEASED]),
            search_id.in_([search.id for search in searches]),
        )
    ):
        open_ids.setdefault(sid, []).append(task_id)
    done = 0
    for search in searches:
        task_ids = open_ids.get(search.id, [])
        timeout = WATCH_SEARCH_TIMEOUT if search.watch_id else SEARCH_TIMEOUT
        if task_ids and now - search.created_at < timeout:
            continue
        timed_out = session.scalars(select(Task).where(Task.id.in_(task_ids))) if task_ids else []
        for task in timed_out:
            task.status = TaskStatus.FAILED
            task.last_error = "search timed out"
        complete_search(session, search, now)
        done += 1
    return done
