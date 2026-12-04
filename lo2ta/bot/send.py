"""Synchronous Telegram Bot API calls (for the GitHub tick, which has no long-running bot)."""

import logging
from datetime import datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from lo2ta.bot.logic import Reply, dispatch
from lo2ta.core.models import Outbox
from lo2ta.hub.settings_store import get_setting, set_setting

log = logging.getLogger("lo2ta.bot.send")
API = "https://api.telegram.org/bot{token}/{method}"
HEARTBEAT_KEY = "bot_heartbeat"
BOT_ALIVE_FOR = timedelta(minutes=5)
MAX_SEND_ATTEMPTS = 5


def bot_is_live(session: Session, now: datetime) -> bool:
    """True while the Mac's long-running bot is polling (it writes a heartbeat every minute)."""
    raw = get_setting(session, HEARTBEAT_KEY)
    return bool(raw) and now - datetime.fromisoformat(raw) < BOT_ALIVE_FOR


def beat(session: Session, now: datetime) -> None:
    set_setting(session, HEARTBEAT_KEY, now.isoformat())


class TelegramApi:
    def __init__(self, token: str, client: httpx.Client | None = None):
        self.token = token
        self.http = client or httpx.Client(timeout=30)

    def call(self, method: str, **params):
        resp = self.http.post(API.format(token=self.token, method=method), json=params)
        data = resp.json()
        if not data.get("ok"):
            raise RuntimeError(f"{method}: {data.get('description')}")
        return data["result"]

    def send(self, chat_id: int, reply: Reply) -> None:
        markup = None
        if reply.buttons:
            markup = {
                "inline_keyboard": [
                    [
                        {
                            "text": b["text"],
                            **({"url": b["url"]} if "url" in b else {"callback_data": b["data"]}),
                        }
                        for b in row
                    ]
                    for row in reply.buttons
                ]
            }
        extra = {"reply_markup": markup} if markup else {}
        if reply.html:
            extra["parse_mode"] = "HTML"
        if reply.photo_url and _caption_len(reply) <= 1024:
            try:
                self.call(
                    "sendPhoto", chat_id=chat_id, photo=reply.photo_url, caption=reply.text, **extra
                )
                return
            except RuntimeError:
                pass  # unusable image: fall back to text
        self.call(
            "sendMessage", chat_id=chat_id, text=reply.text, disable_web_page_preview=True, **extra
        )


def drain_outbox(session: Session, api: TelegramApi, now: datetime, limit: int = 100) -> int:
    sent = 0
    for msg in session.scalars(
        select(Outbox)
        .where(Outbox.sent_at.is_(None), Outbox.attempts < MAX_SEND_ATTEMPTS)
        .order_by(Outbox.id)
        .limit(limit)
    ):
        try:
            api.send(msg.chat_id, Reply(msg.text, msg.buttons, msg.photo_url, msg.html))
            msg.sent_at = now
            sent += 1
        except httpx.TimeoutException as e:
            msg.sent_at = now  # may have been delivered; never risk duplicates
            msg.last_error = f"timed out (may be delivered): {e}"
        except (RuntimeError, httpx.HTTPError) as e:
            msg.attempts += 1
            msg.last_error = str(e)[:500]
        session.commit()
    return sent


def process_updates(session: Session, api: TelegramApi, now: datetime) -> int:
    """Answer messages that arrived while the Mac bot was offline."""
    updates = api.call("getUpdates", timeout=0, allowed_updates=["message", "callback_query"])
    for upd in updates:
        try:
            if "callback_query" in upd:
                cq = upd["callback_query"]
                frm = cq["from"]
                replies = dispatch(
                    session, frm["id"], _name(frm), now, callback_data=cq.get("data", "")
                )
                api.call("answerCallbackQuery", callback_query_id=cq["id"])
                chat_id = cq["message"]["chat"]["id"] if cq.get("message") else frm["id"]
            elif "message" in upd and upd["message"].get("text"):
                msg = upd["message"]
                frm = msg["from"]
                replies = dispatch(session, frm["id"], _name(frm), now, text=msg["text"])
                chat_id = msg["chat"]["id"]
            else:
                continue
            session.commit()
            for reply in replies:
                api.send(chat_id, reply)
        except Exception:
            session.rollback()
            log.exception("update %s failed", upd.get("update_id"))
    if updates:  # confirm them so they are not delivered again
        api.call("getUpdates", offset=updates[-1]["update_id"] + 1, timeout=0, limit=1)
    return len(updates)


def _name(frm: dict) -> str:
    return " ".join(x for x in (frm.get("first_name"), frm.get("last_name")) if x)


def _caption_len(reply) -> int:
    from lo2ta.hub.display import visible_length

    return visible_length(reply.text) if reply.html else len(reply.text)
