"""Telegram wiring (python-telegram-bot): routes updates to `lo2ta.bot.logic` and drains the
outbox. Runs in the hub process (see `lo2ta.hub.server`)."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import BadRequest, Forbidden, RetryAfter, TelegramError, TimedOut
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from lo2ta.bot import logic
from lo2ta.core.models import Outbox

log = logging.getLogger("lo2ta.bot")
OUTBOX_BATCH = 20
MAX_SEND_ATTEMPTS = 5


def markup(buttons: list[list[dict]] | None) -> InlineKeyboardMarkup | None:
    if not buttons:
        return None
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(b["text"], url=b["url"])
                if "url" in b
                else InlineKeyboardButton(b["text"], callback_data=b["data"])
                for b in row
            ]
            for row in buttons
        ]
    )


async def send(bot, chat_id: int, reply: logic.Reply) -> None:
    kb = markup(reply.buttons)
    mode = "HTML" if reply.html else None
    if reply.photo_url and _caption_len(reply) <= 1024:
        try:
            await bot.send_photo(
                chat_id, reply.photo_url, caption=reply.text, reply_markup=kb, parse_mode=mode
            )
            return
        except BadRequest:
            pass  # bad/blocked image URL: fall back to text
    await bot.send_message(
        chat_id, reply.text, reply_markup=kb, disable_web_page_preview=True, parse_mode=mode
    )


def build_application(
    token: str,
    session_factory: sessionmaker[Session],
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> Application:
    app = Application.builder().token(token).build()

    async def on_update(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        tg = update.effective_user
        if tg is None or update.effective_chat is None:
            return
        cq = update.callback_query
        text = None if cq else (update.effective_message.text if update.effective_message else None)
        if cq is None and not text:
            return
        with session_factory() as session:
            replies = logic.dispatch(
                session,
                tg.id,
                tg.full_name,
                clock(),
                text=text,
                callback_data=cq.data if cq else None,
            )
            session.commit()
        if cq is not None:
            await cq.answer()
        for reply in replies:
            await send(context.bot, update.effective_chat.id, reply)

    # Commands and plain text go through one dispatcher (shared with the GitHub tick).
    app.add_handler(MessageHandler(filters.TEXT, on_update))
    app.add_handler(CallbackQueryHandler(on_update))

    async def heartbeat(context: ContextTypes.DEFAULT_TYPE) -> None:
        from lo2ta.bot.send import beat

        try:
            with session_factory() as session:
                beat(session, clock())
                session.commit()
        except Exception:
            log.exception("heartbeat failed")

    app.job_queue.run_repeating(heartbeat, interval=60, first=0, name="heartbeat")

    async def drain_outbox(context: ContextTypes.DEFAULT_TYPE) -> None:
        with session_factory() as session:
            pending = session.scalars(
                select(Outbox)
                .where(Outbox.sent_at.is_(None), Outbox.attempts < MAX_SEND_ATTEMPTS)
                .order_by(Outbox.id)
                .limit(OUTBOX_BATCH)
            ).all()
            for msg in pending:
                try:
                    await send(
                        context.bot,
                        msg.chat_id,
                        logic.Reply(msg.text, msg.buttons, msg.photo_url, msg.html),
                    )
                    msg.sent_at = clock()
                except RetryAfter as e:
                    log.warning("telegram rate limit, retry after %s", e.retry_after)
                    break
                except TimedOut as e:
                    # Telegram may have delivered it already; resending risks duplicates.
                    msg.sent_at = clock()
                    msg.last_error = f"timed out (may be delivered): {e}"
                except Forbidden as e:  # user blocked the bot
                    msg.attempts = MAX_SEND_ATTEMPTS
                    msg.last_error = str(e)
                except TelegramError as e:
                    msg.attempts += 1
                    msg.last_error = str(e)
                session.commit()

    app.job_queue.run_repeating(drain_outbox, interval=5, first=5, name="outbox")
    return app


def _caption_len(reply) -> int:
    from lo2ta.hub.display import visible_length

    return visible_length(reply.text) if reply.html else len(reply.text)
