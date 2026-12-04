"""Bot behaviour, independent of the Telegram library (so it is testable without a token).

Every handler returns a list of `Reply` objects; `lo2ta.bot.app` sends them.
"""

import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lo2ta.adapters.registry import adapter_for_url, domain_of, seed_sites
from lo2ta.core.i18n import category_name, fmt_price, t
from lo2ta.core.models import (
    ALL_CATEGORIES,
    Listing,
    Product,
    Role,
    Site,
    Task,
    TaskKind,
    TaskStatus,
    TrustedSeller,
    User,
    Watch,
    Worker,
)
from lo2ta.core.pricing import effective_price
from lo2ta.hub.cards import (
    best_image,
    latest_obs,
    product_card,
    product_rows,
    product_title,
    user_watch,
)
from lo2ta.hub.ingest import seller_key
from lo2ta.hub.scheduler.service import enqueue_page
from lo2ta.hub.settings_store import set_setting

URL_RE = re.compile(r"https?://\S+")
LINK_PRIORITY = 100
FRESH_ENOUGH = timedelta(hours=1)


@dataclass
class Reply:
    text: str
    buttons: list[list[dict]] | None = None
    photo_url: str | None = None
    html: bool = False  # text is Telegram HTML (dynamic values escaped)


@dataclass
class State:
    """Per-chat conversation state, stored in the settings table (see `dispatch`)."""

    data: dict = field(default_factory=dict)


def admin_id() -> int | None:
    raw = os.environ.get("LO2TA_ADMIN_TELEGRAM_ID", "").strip()
    return int(raw) if raw.isdigit() else None


def get_user(session: Session, telegram_id: int, name: str = "") -> User | None:
    user = session.scalar(select(User).where(User.telegram_id == telegram_id))
    if user is None and telegram_id == admin_id():
        user = User(telegram_id=telegram_id, display_name=name, role=Role.ADMIN)
        session.add(user)
        session.flush()
    if user is not None and name and not user.display_name:
        user.display_name = name
    return user if user is not None and user.active else None


def parse_price(text: str) -> int | None:
    digits = text.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩٬٫", "0123456789,."))
    m = re.search(r"\d[\d,]*(?:\.\d+)?", digits)
    if not m:
        return None
    value = float(m.group(0).replace(",", ""))
    return round(value * 100) if 0 < value < 10_000_000 else None


# --- start / help ---------------------------------------------------------------------------


def start(session: Session, telegram_id: int, name: str) -> list[Reply]:
    user = get_user(session, telegram_id, name)
    if user is None:
        return [Reply(t("not_allowed", "ar", telegram_id=telegram_id))]
    return [Reply(t("welcome", user.language))]


def help_(user: User) -> list[Reply]:
    return [Reply(t("help", user.language))]


# --- add by link ----------------------------------------------------------------------------


def _site_for(session: Session, adapter) -> Site:
    domain = adapter.domains[0].removeprefix("www.")
    site = session.scalar(select(Site).where(Site.domain == domain))
    if site is None:
        seed_sites(session)
        site = session.scalar(select(Site).where(Site.domain == domain))
    return site


def add_link(session: Session, user: User, url: str, now: datetime) -> list[Reply]:
    lang = user.language
    adapter = adapter_for_url(url)
    if adapter is None:
        from lo2ta.hub.discovery import note_candidate

        replies = note_candidate(session, user, url, now)
        if replies is not None:
            return replies
        return [Reply(t("store_not_supported", lang))]
    site = _site_for(session, adapter)
    canonical = adapter.canonical_url(url)
    listing = session.scalar(
        select(Listing).where(
            Listing.site_id == site.id, Listing.url == canonical, Listing.product_id.is_not(None)
        )
    )
    product_id = None
    if listing is not None:
        product = session.get(Product, listing.product_id)
        product_id = product.id
        obs = latest_obs(session, listing.id)
        if obs is not None and now - obs.observed_at < FRESH_ENOUGH:
            watch_row = user_watch(session, user, product.id)
            return [product_card(session, product, lang, now, watch_row)]
    # New links get their product after the first fetch, by matching (lo2ta.hub.alerts).
    request_page(session, site.id, canonical, product_id, user.telegram_id, now)
    return [Reply(t("fetching", lang))]


def request_page(
    session: Session, site_id: int, url: str, product_id: int | None, chat_id: int, now: datetime
) -> None:
    payload: dict = {"reply_chats": [chat_id]}
    if product_id is not None:
        payload["product_id"] = product_id
    task = enqueue_page(session, site_id, url, now, payload=payload, priority=LINK_PRIORITY)
    if task is None:  # already queued: attach this user's reply to it and bump priority
        task = session.scalar(
            select(Task).where(
                Task.site_id == site_id,
                Task.url == url,
                Task.kind == TaskKind.FETCH_PAGE,
                Task.status.in_([TaskStatus.PENDING, TaskStatus.LEASED]),
            )
        )
        old = task.payload or {}
        task.payload = {
            **old,
            **({"product_id": product_id} if product_id is not None else {}),
            "reply_chats": list(dict.fromkeys([*(old.get("reply_chats") or []), chat_id])),
            "replied": False,
        }
        task.priority = max(task.priority, LINK_PRIORITY)
        if task.status == TaskStatus.PENDING:
            task.not_before = min(task.not_before, now)


# --- free text ------------------------------------------------------------------------------

# A reply counts as a target price only if it is just a number (optionally with a currency).
PRICE_ONLY_RE = re.compile(r"^[\d٠-٩][\d٠-٩,٬.٫\s]*(?:ج\.?\s?م\.?|جنيه|egp|le)?$", re.I)
AWAIT_TARGET_FOR = timedelta(minutes=15)


def _await_target(state: State, watch_id: int, now: datetime) -> None:
    state.data["awaiting_target"] = watch_id
    state.data["awaiting_since"] = now.isoformat()


def _awaiting_target(state: State, now: datetime) -> int | None:
    """The watch waiting for a target price, if the prompt is recent; otherwise forget it."""
    watch_id = state.data.get("awaiting_target")
    since = state.data.get("awaiting_since")
    if watch_id is None:
        return None
    if since is None or now - datetime.fromisoformat(since) > AWAIT_TARGET_FOR:
        _clear_target(state)
        return None
    return watch_id


def _clear_target(state: State) -> None:
    state.data.pop("awaiting_target", None)
    state.data.pop("awaiting_since", None)


def text_message(
    session: Session, user: User, text: str, state: State, now: datetime
) -> list[Reply]:
    lang = user.language
    watch_id = _awaiting_target(state, now)
    if watch_id is not None and PRICE_ONLY_RE.match(text.strip()):
        price = parse_price(text)
        if price is None:
            return [Reply(t("invalid_price", lang))]
        watch = session.get(Watch, watch_id)
        _clear_target(state)
        if watch is None or watch.user_id != user.id:
            return []
        watch.target_price_piasters = price
        watch.active = True
        return [Reply(t("target_set", lang, price=fmt_price(price, lang)))]
    m = URL_RE.search(text)
    if m:
        _clear_target(state)
        return add_link(session, user, m.group(0).rstrip(").,"), now)
    query = " ".join(text.split())
    if len(query) >= 3:
        from lo2ta.hub.search import start_search

        return start_search(session, user, query, now)
    return help_(user)


# --- watchlist ------------------------------------------------------------------------------


def watch(
    session: Session, user: User, product_id: int, state: State, now: datetime
) -> list[Reply]:
    lang = user.language
    w = session.scalar(
        select(Watch).where(Watch.user_id == user.id, Watch.product_id == product_id)
    )
    if w is None:
        if session.get(Product, product_id) is None:
            return []
        w = Watch(user_id=user.id, product_id=product_id)
        session.add(w)
        session.flush()
    w.active = True
    _await_target(state, w.id, now)
    return [
        Reply(
            t("watch_added", lang),
            [[{"text": t("btn_no_target", lang), "data": f"notarget:{w.id}"}]],
        )
    ]


def no_target(session: Session, user: User, watch_id: int, state: State) -> list[Reply]:
    w = session.get(Watch, watch_id)
    _clear_target(state)
    if w is None or w.user_id != user.id:
        return []
    w.target_price_piasters = None
    return [Reply(t("target_cleared", user.language))]


def ask_target(
    session: Session, user: User, watch_id: int, state: State, now: datetime
) -> list[Reply]:
    w = session.get(Watch, watch_id)
    if w is None or w.user_id != user.id:
        return []
    _await_target(state, w.id, now)
    return [
        Reply(
            t("ask_target", user.language, title=_short_name(w.product)),
            [[{"text": t("btn_no_target", user.language), "data": f"notarget:{w.id}"}]],
        )
    ]


def _short_name(product) -> str:
    from lo2ta.hub.display import display_name

    return display_name(product_title(product), product.brand)


def unwatch(session: Session, user: User, watch_id: int) -> list[Reply]:
    w = session.get(Watch, watch_id)
    if w is None or w.user_id != user.id:
        return []
    w.active = False
    from lo2ta.hub.display import display_name, esc

    name = display_name(product_title(w.product), w.product.brand)
    return [Reply(t("watch_stopped", user.language, title=esc(name)), html=True)]


LIST_PAGE = 5


def watchlist(session: Session, user: User, now: datetime, page: int = 1) -> list[Reply]:
    """One message per product (image, name, specs, price with store link), five per page,
    then a page message with previous/next."""
    from lo2ta.hub.display import display_name, esc, link, spec_line

    lang = user.language
    watches = session.scalars(
        select(Watch)
        .where(Watch.user_id == user.id, Watch.active.is_(True))
        .order_by(Watch.created_at, Watch.id)
    ).all()
    if not watches:
        return [Reply(t("watchlist_empty", lang))]
    pages = (len(watches) + LIST_PAGE - 1) // LIST_PAGE
    page = min(max(page, 1), pages)
    replies = []
    for n, w in enumerate(
        watches[(page - 1) * LIST_PAGE : page * LIST_PAGE], (page - 1) * LIST_PAGE + 1
    ):
        product = w.product
        title = product_title(product)
        rows = product_rows(session, product, now)
        lines = [f"<b>{n}. {esc(display_name(title, product.brand))}</b>"]
        specs = spec_line(title, product.brand, lang)
        if specs:
            lines.append(esc(specs))
        if rows:
            store = link(rows[0].listing.url, rows[0].listing.site.name)
            lines.append(
                t("list_item_price", lang, price=fmt_price(rows[0].price, lang), store=store)
            )
        else:
            lines.append(t("no_price_yet", lang))
        if w.target_price_piasters:
            lines.append(
                t("list_item_target", lang, price=fmt_price(w.target_price_piasters, lang))
            )
        buttons = [
            [
                {"text": t("btn_details", lang), "data": f"card:{product.id}"},
                {"text": t("btn_unwatch", lang), "data": f"unwatch:{w.id}"},
            ]
        ]
        replies.append(Reply("\n".join(lines), buttons, best_image(product, rows), html=True))
    nav = []
    # Telegram lays buttons left to right; in Arabic "next" sits on the left.
    if page < pages:
        nav.append({"text": t("btn_next", lang), "data": f"list:{page + 1}"})
    if page > 1:
        nav.append({"text": t("btn_prev", lang), "data": f"list:{page - 1}"})
    if lang != "ar":
        nav.reverse()
    replies.append(
        Reply(
            t("list_nav", lang, count=len(watches), page=page, pages=pages),
            [nav] if nav else None,
            html=True,
        )
    )
    return replies


# --- settings -------------------------------------------------------------------------------


def settings(user: User) -> list[Reply]:
    lang = user.language
    cats = ", ".join(category_name(c, lang) for c in user.alert_categories) or "—"
    text = t(
        "settings",
        lang,
        language="العربية" if lang == "ar" else "English",
        shared=t("off" if user.shared_alerts_muted else "on", lang),
        cats=cats,
    )
    buttons = [
        [{"text": t("btn_lang", lang), "data": "lang"}],
        [
            {
                "text": t(
                    "btn_toggle_shared",
                    lang,
                    state=t("turn_on" if user.shared_alerts_muted else "turn_off", lang),
                ),
                "data": "shared",
            }
        ],
    ]
    for c in ALL_CATEGORIES:
        mark = "✅" if c in user.alert_categories else "⬜"
        buttons.append([{"text": f"{mark} {category_name(c, lang)}", "data": f"cat:{c}"}])
    return [Reply(text, buttons)]


def toggle(user: User, what: str) -> list[Reply]:
    if what == "lang":
        user.language = "en" if user.language == "ar" else "ar"
    elif what == "shared":
        user.shared_alerts_muted = not user.shared_alerts_muted
    elif what.startswith("cat:"):
        cat = what[4:]
        cats = list(user.alert_categories or [])
        user.alert_categories = [c for c in cats if c != cat] if cat in cats else [*cats, cat]
    return settings(user)


# --- callbacks ------------------------------------------------------------------------------


def callback(session: Session, user: User, data: str, state: State, now: datetime) -> list[Reply]:
    action, _, arg = data.partition(":")
    if action == "watch":
        return watch(session, user, int(arg), state, now)
    if action == "notarget":
        return no_target(session, user, int(arg), state)
    if action == "target":
        return ask_target(session, user, int(arg), state, now)
    if action == "unwatch":
        return unwatch(session, user, int(arg))
    if action == "list":
        return watchlist(session, user, now, page=int(arg or 1))
    if action == "card":
        product = session.get(Product, int(arg))
        if product is None:
            return []
        return [
            product_card(
                session, product, user.language, now, user_watch(session, user, product.id)
            )
        ]
    if action in ("lang", "shared"):
        return toggle(user, action)
    if action == "cat":
        return toggle(user, data)
    if action == "hist":
        from lo2ta.hub.history import history_reply

        return history_reply(session, user, int(arg), now)
    if action in ("same", "diff"):
        from lo2ta.hub.matching import record_match_answer

        return record_match_answer(session, user, int(arg), same=action == "same", now=now)
    if action == "pick":
        from lo2ta.hub.search import pick_result

        return pick_result(session, user, int(arg), now)
    return []


# --- admin ----------------------------------------------------------------------------------


def _require_admin(user: User) -> list[Reply] | None:
    return None if user.role == Role.ADMIN else [Reply(t("admin_only", user.language))]


def admin_command(session: Session, user: User, cmd: str, args: list[str]) -> list[Reply]:
    if (denied := _require_admin(user)) is not None:
        return denied
    lang = user.language
    if cmd == "adduser":
        if not args or not args[0].lstrip("-").isdigit():
            return [Reply(t("usage", lang, usage="/adduser <telegram_id>"))]
        tid = int(args[0])
        u = session.scalar(select(User).where(User.telegram_id == tid))
        if u is None:
            session.add(User(telegram_id=tid, language=lang))
        else:
            u.active = True
        return [Reply(t("user_added", lang, telegram_id=tid))]
    if cmd == "removeuser":
        if not args or not args[0].lstrip("-").isdigit():
            return [Reply(t("usage", lang, usage="/removeuser <telegram_id>"))]
        tid = int(args[0])
        u = session.scalar(select(User).where(User.telegram_id == tid))
        if u is not None and u.id != user.id:
            u.active = False
        return [Reply(t("user_removed", lang, telegram_id=tid))]
    if cmd == "users":
        users = session.scalars(select(User).order_by(User.id)).all()
        return [
            Reply(
                "\n".join(
                    f"{u.telegram_id} · {u.display_name or '—'} · {u.role.value}"
                    f"{'' if u.active else ' · ✖'}"
                    for u in users
                )
            )
        ]
    if cmd == "zone":
        if not args:
            return [Reply(t("usage", lang, usage="/zone <governorate>"))]
        zone = " ".join(args)
        set_setting(session, "delivery_zone", zone)
        return [Reply(t("zone_set", lang, zone=zone))]
    if cmd == "trust":
        if len(args) < 2:
            return [Reply(t("usage", lang, usage="/trust <domain> <seller name>"))]
        domain = domain_of("https://" + args[0])
        site = session.scalar(select(Site).where(Site.domain == domain))
        if site is None:
            return [Reply(t("usage", lang, usage="/trust amazon.eg Samsung Official Store"))]
        name = " ".join(args[1:])
        key = seller_key(name)
        if not session.scalar(
            select(TrustedSeller).where(
                TrustedSeller.site_id == site.id, TrustedSeller.seller_key == key
            )
        ):
            session.add(TrustedSeller(site_id=site.id, seller_key=key, seller_name=name))
        return [Reply(t("trusted_added", lang, seller=name, domain=domain))]
    if cmd == "status":
        workers = session.scalars(select(Worker).order_by(Worker.id)).all()
        wtxt = (
            ", ".join(
                f"{w.name} ({w.last_seen_at:%m-%d %H:%M})" if w.last_seen_at else f"{w.name} (—)"
                for w in workers
            )
            or "—"
        )
        pending = session.scalar(
            select(func.count()).select_from(Task).where(Task.status == TaskStatus.PENDING)
        )
        sites = session.scalar(select(func.count()).select_from(Site).where(Site.active.is_(True)))
        return [Reply(t("status", lang, workers=wtxt, pending=pending, sites=sites))]
    return []


def best_price(session: Session, product: Product, now: datetime) -> int | None:
    rows = product_rows(session, product, now)
    return rows[0].price if rows else None


__all__ = [
    "Reply",
    "State",
    "add_link",
    "admin_command",
    "best_price",
    "callback",
    "effective_price",
    "get_user",
    "help_",
    "parse_price",
    "settings",
    "start",
    "text_message",
    "watchlist",
]


# --- one entry point for every update (used by the live bot and by the GitHub tick) ---------

ADMIN_COMMANDS = ("adduser", "removeuser", "users", "zone", "trust", "status")


def load_state(session: Session, telegram_id: int) -> State:
    from lo2ta.hub.settings_store import get_setting

    return State(dict(get_setting(session, f"chat_state:{telegram_id}") or {}))


def save_state(session: Session, telegram_id: int, state: State) -> None:
    set_setting(session, f"chat_state:{telegram_id}", state.data or None)


def dispatch(
    session: Session,
    telegram_id: int,
    name: str,
    now: datetime,
    text: str | None = None,
    callback_data: str | None = None,
) -> list[Reply]:
    """Route one Telegram update. Conversation state lives in the database so the Mac bot and
    the GitHub tick can take turns answering the same chat."""
    user = get_user(session, telegram_id, name)
    if user is None:
        return start(session, telegram_id, name)
    state = load_state(session, telegram_id)
    try:
        if callback_data is not None:
            return callback(session, user, callback_data, state, now)
        text = (text or "").strip()
        if text.startswith("/"):
            cmd, *args = text[1:].split()
            cmd = cmd.split("@")[0].lower()
            if cmd == "start":
                return start(session, telegram_id, name)
            if cmd == "help":
                return help_(user)
            if cmd == "list":
                return watchlist(session, user, now)
            if cmd == "settings":
                return settings(user)
            if cmd == "dashboard":
                from lo2ta.hub.dashboard import dashboard_link_reply

                return dashboard_link_reply(session, user, now)
            if cmd in ADMIN_COMMANDS:
                return admin_command(session, user, cmd, args)
            return help_(user)
        return text_message(session, user, text, state, now)
    finally:
        save_state(session, telegram_id, state)
