"""Web dashboard (spec §7.7): server-rendered pages on the hub, no front-end build, no
passwords — access through a signed link from the bot (`/dashboard`), valid 24 hours."""

import base64
import hashlib
import hmac
import html
import os
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from lo2ta.core.i18n import category_name, fmt_price, t
from lo2ta.core.models import DealEvent, Product, Site, User, Watch
from lo2ta.core.pricing import daily_lows
from lo2ta.hub.cards import history, product_title, store_name
from lo2ta.hub.history import summary_lines
from lo2ta.hub.settings_store import get_setting, set_setting

LINK_TTL = timedelta(hours=24)
PALETTE = ["#2a6fdb", "#e4572e", "#17a398", "#f3a712", "#8e44ad", "#5d6d7e", "#c0392b"]


def _secret(session: Session) -> bytes:
    env = os.environ.get("LO2TA_SECRET", "").strip()
    if env:
        return env.encode()
    stored = get_setting(session, "dashboard_secret")
    if not stored:
        stored = secrets.token_hex(32)
        set_setting(session, "dashboard_secret", stored)
        session.flush()
    return stored.encode()


def make_token(session: Session, user_id: int, now: datetime) -> str:
    expires = int((now + LINK_TTL).timestamp())
    body = f"{user_id}.{expires}"
    sig = hmac.new(_secret(session), body.encode(), hashlib.sha256).digest()[:16]
    return f"{body}.{base64.urlsafe_b64encode(sig).decode().rstrip('=')}"


def read_token(session: Session, token: str, now: datetime) -> int | None:
    try:
        user_id, expires, sig = token.split(".")
        expected = hmac.new(
            _secret(session), f"{user_id}.{expires}".encode(), hashlib.sha256
        ).digest()[:16]
        given = base64.urlsafe_b64decode(sig + "=" * (-len(sig) % 4))
    except (ValueError, TypeError):
        return None
    if not hmac.compare_digest(expected, given) or int(expires) < now.timestamp():
        return None
    return int(user_id)


def _base_url() -> str | None:
    url = os.environ.get("LO2TA_PUBLIC_URL", "").strip().rstrip("/")
    return url or None


def product_url(user: User, product_id: int, now: datetime) -> str | None:
    from sqlalchemy.orm import object_session

    base = _base_url()
    if base is None:
        return None
    return f"{base}/d/{make_token(object_session(user), user.id, now)}/p/{product_id}"


def dashboard_link_reply(session: Session, user: User, now: datetime):
    from lo2ta.bot.logic import Reply

    base = _base_url()
    if base is None:
        return [Reply(t("dashboard_unavailable", user.language))]
    return [
        Reply(
            t("dashboard_link", user.language, url=f"{base}/d/{make_token(session, user.id, now)}")
        )
    ]


# --- HTML ---------------------------------------------------------------------------------------

CSS = """
*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,"Segoe UI",Tahoma,
sans-serif;background:#f6f7f9;color:#1d2330}header{background:#fff;border-bottom:1px solid #e3e6ea;
padding:12px 20px;display:flex;gap:20px;align-items:center}header b{font-size:18px}
header a{color:#2a6fdb;text-decoration:none}main{max-width:1100px;margin:20px auto;padding:0 16px}
.card{background:#fff;border:1px solid #e3e6ea;border-radius:10px;padding:16px;margin-bottom:16px}
table{width:100%;border-collapse:collapse}th,td{padding:8px 6px;border-bottom:1px solid #eef0f3;
text-align:start;font-size:14px}th{color:#5d6d7e;font-weight:600}.num{direction:ltr;
unicode-bidi:isolate;white-space:nowrap}.ok{color:#17a398}.bad{color:#c0392b}.muted{color:#7b8794}
.tabs a{margin-inline-end:12px}.legend span{display:inline-block;margin-inline-end:14px;font-size:13px}
.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-inline-end:4px}
"""


def page(title: str, body: str, lang: str, token: str) -> HTMLResponse:
    rtl = lang == "ar"
    nav = (
        f'<a href="/d/{token}">{"العروض" if rtl else "Deals"}</a>'
        f'<a href="/d/{token}/watch">{"المتابعة" if rtl else "Watchlist"}</a>'
        f'<a href="/d/{token}/stores">{"المتاجر" if rtl else "Stores"}</a>'
    )
    return HTMLResponse(
        f'<!doctype html><html lang="{lang}" dir="{"rtl" if rtl else "ltr"}"><head>'
        f'<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<meta name="robots" content="noindex"><title>{html.escape(title)}</title>'
        f"<style>{CSS}</style></head><body><header><b>لقطة · Lo2ta</b>{nav}</header>"
        f"<main>{body}</main></body></html>"
    )


def svg_chart(series: dict[str, list[tuple[datetime, int]]], lang: str) -> str:
    points = [p for s in series.values() for p in s]
    if not points:
        return f'<p class="muted">{t("no_price_yet", lang)}</p>'
    w, h, pad = 1000, 320, 50
    t0 = min(p[0] for p in points).timestamp()
    t1 = max(p[0] for p in points).timestamp() or t0 + 1
    lo = min(p[1] for p in points)
    hi = max(p[1] for p in points)
    if hi == lo:
        hi, lo = hi * 1.05, lo * 0.95

    def xy(ts: datetime, v: int) -> tuple[float, float]:
        x = pad + (ts.timestamp() - t0) / max(t1 - t0, 1) * (w - 2 * pad)
        y = h - pad - (v - lo) / (hi - lo) * (h - 2 * pad)
        return x, y

    parts = [f'<svg viewBox="0 0 {w} {h}" width="100%" role="img" style="direction:ltr">']
    for i in range(5):
        v = lo + (hi - lo) * i / 4
        _, y = xy(datetime.fromtimestamp(t0, UTC), v)
        parts.append(
            f'<line x1="{pad}" x2="{w - pad}" y1="{y:.1f}" y2="{y:.1f}" stroke="#eef0f3"/>'
            f'<text x="4" y="{y + 4:.1f}" font-size="11" fill="#7b8794">'
            f"{v / 100:,.0f}</text>"
        )
    legend = []
    for i, (name, pts) in enumerate(series.items()):
        color = PALETTE[i % len(PALETTE)]
        coords = " ".join(f"{x:.1f},{y:.1f}" for x, y in (xy(ts, v) for ts, v in sorted(pts)))
        parts.append(f'<polyline fill="none" stroke="{color}" stroke-width="2" points="{coords}"/>')
        legend.append(f'<span><i style="background:{color}"></i>{html.escape(name)}</span>')
    for ts in (t0, t1):
        x, _ = xy(datetime.fromtimestamp(ts, UTC), lo)
        label = datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%d")
        parts.append(
            f'<text x="{x:.1f}" y="{h - 15}" font-size="11" fill="#7b8794" '
            f'text-anchor="middle">{label}</text>'
        )
    parts.append("</svg>")
    return "".join(parts) + f'<div class="legend">{"".join(legend)}</div>'


def mount_dashboard(app: FastAPI, session_factory: sessionmaker[Session], clock=None) -> None:
    clock = clock or (lambda: datetime.now(UTC))

    def auth(session: Session, token: str) -> User:
        user_id = read_token(session, token, clock())
        user = session.get(User, user_id) if user_id else None
        if user is None or not user.active:
            raise HTTPException(403, "link expired")
        return user

    @app.get("/d/{token}", response_class=HTMLResponse)
    def deals_page(token: str):
        with session_factory() as session:
            user = auth(session, token)
            lang = user.language
            events = session.scalars(
                select(DealEvent)
                .where(DealEvent.created_at > clock() - timedelta(days=7))
                .order_by(DealEvent.created_at.desc())
                .limit(100)
            ).all()
            rows = []
            for ev in events:
                lst = ev.listing
                title = (lst.product.title if lst.product else "") or lst.title
                kind = ev.details.get("kind", "")
                rows.append(
                    f'<tr><td><a href="{html.escape(lst.url)}" target="_blank" rel="noopener">'
                    f"{html.escape(title[:90])}</a></td><td>{html.escape(store_name(lst))}</td>"
                    f'<td class="num">{fmt_price(ev.price_piasters, lang)}</td>'
                    f'<td class="num">{fmt_price(ev.reference_piasters, lang)}</td>'
                    f'<td class="num">{ev.discount_pct if ev.discount_pct is not None else "—"}%</td>'
                    f'<td class="num">{ev.honesty_score if ev.honesty_score is not None else "—"}</td>'
                    f"<td>{category_name(ev.category, lang) if ev.category else '—'}</td>"
                    f"<td>{html.escape(ev.level.value)} · {html.escape(kind)}</td></tr>"
                )
            head = (
                ("المنتج", "المتجر", "السعر", "المعتاد", "الخصم", "المصداقية", "الفئة", "النوع")
                if lang == "ar"
                else (
                    "Product",
                    "Store",
                    "Price",
                    "Usual",
                    "Discount",
                    "Honesty",
                    "Category",
                    "Type",
                )
            )
            body = (
                f'<div class="card"><h2>{"عروض آخر 7 أيام" if lang == "ar" else "Deals, last 7 days"}'
                f"</h2><table><tr>{''.join(f'<th>{h}</th>' for h in head)}</tr>"
                f"{''.join(rows) or '<tr><td class=muted>—</td></tr>'}</table></div>"
            )
            session.commit()
            return page("Lo2ta", body, lang, token)

    @app.get("/d/{token}/watch", response_class=HTMLResponse)
    def watch_page(token: str):
        with session_factory() as session:
            user = auth(session, token)
            lang = user.language
            items = []
            for w in session.scalars(
                select(Watch).where(Watch.user_id == user.id, Watch.active.is_(True))
            ):
                items.append(
                    f'<tr><td><a href="/d/{token}/p/{w.product_id}">'
                    f"{html.escape(product_title(w.product)[:100])}</a></td>"
                    f'<td class="num">{fmt_price(w.target_price_piasters, lang)}</td></tr>'
                )
            head = ("المنتج", "السعر المستهدف") if lang == "ar" else ("Product", "Target")
            body = (
                f"<div class=card><table><tr><th>{head[0]}</th><th>{head[1]}</th></tr>"
                f"{''.join(items) or '<tr><td class=muted>—</td></tr>'}</table></div>"
            )
            return page("Lo2ta", body, lang, token)

    @app.get("/d/{token}/p/{product_id}", response_class=HTMLResponse)
    def product_page(token: str, product_id: int, days: int = 90):
        with session_factory() as session:
            user = auth(session, token)
            lang = user.language
            product = session.get(Product, product_id)
            if product is None:
                raise HTTPException(404)
            since = clock() - timedelta(days=max(1, min(days, 730)))
            series: dict[str, list[tuple[datetime, int]]] = {}
            for listing in product.listings:
                name = store_name(listing) + (
                    f" · {listing.seller_name}" if listing.seller_name else ""
                )
                pts = [
                    (datetime.combine(d, datetime.min.time(), UTC), p)
                    for d, p in daily_lows(history(session, listing.id)).items()
                    if datetime.combine(d, datetime.min.time(), UTC) >= since
                ]
                if pts:
                    series[name] = pts
            tabs = "".join(
                f'<a href="?days={d}">{d} {"يومًا" if lang == "ar" else "days"}</a>'
                for d in (30, 90, 180, 365)
            )
            summary = "<br>".join(
                html.escape(x) for x in summary_lines(session, product, lang, clock())
            )
            body = (
                f"<div class=card><h2>{html.escape(product_title(product)[:200])}</h2>"
                f'<div class="tabs">{tabs}</div>{svg_chart(series, lang)}</div>'
                f"<div class=card>{summary}</div>"
            )
            return page(product_title(product)[:60], body, lang, token)

    @app.get("/d/{token}/stores", response_class=HTMLResponse)
    def stores_page(token: str):
        with session_factory() as session:
            user = auth(session, token)
            lang = user.language
            rows = []
            for s in session.scalars(select(Site).order_by(Site.tier, Site.name)):
                health = "ok" if s.consecutive_failures == 0 else "bad"
                rows.append(
                    f"<tr><td>{html.escape(s.name)}</td><td class=num>{html.escape(s.domain)}</td>"
                    f"<td>{s.tier}</td><td class=num>{s.last_success_at or '—'}</td>"
                    f'<td class="{health} num">{s.consecutive_failures}</td>'
                    f"<td>{'✓' if s.active else '✖'}</td></tr>"
                )
            head = (
                ("المتجر", "النطاق", "المستوى", "آخر نجاح", "إخفاقات متتالية", "مفعّل")
                if lang == "ar"
                else ("Store", "Domain", "Tier", "Last success", "Failures", "Active")
            )
            body = (
                f"<div class=card><table><tr>{''.join(f'<th>{h}</th>' for h in head)}</tr>"
                f"{''.join(rows)}</table></div>"
            )
            return page("Lo2ta", body, lang, token)
