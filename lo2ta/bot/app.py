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
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from lo2ta.bot import logic
from lo2ta.core.models import Outbox

log = logging.getLogger("lo2ta.bot")
ADMIN_COMMANDS = ("adduser", "removeuser", "users", "zone", "trust", "status")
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
    if reply.photo_url and len(reply.text) <= 1024:
        try:
            await bot.send_photo(chat_id, reply.photo_url, caption=reply.text, reply_markup=kb)
            return
        except BadRequest:
            pass  # bad/blocked image URL: fall back to text
    await bot.send_message(chat_id, reply.text, reply_markup=kb, disable_web_page_preview=True)


def build_application(
    token: str,
    session_factory: sessionmaker[Session],
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> Application:
    app = Application.builder().token(token).build()

    def with_user(fn):
        async def handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
            tg = update.effective_user
            if tg is None:
                return
            with session_factory() as session:
                user = logic.get_user(session, tg.id, tg.full_name)
                if user is None:
                    replies = logic.start(session, tg.id, tg.full_name)
                else:
                    state = logic.State(context.user_data)
                    replies = fn(session, user, update, context, state)
                session.commit()
            if update.callback_query is not None:
                await update.callback_query.answer()
            for reply in replies:
                await send(context.bot, update.effective_chat.id, reply)

        return handler

    app.add_handler(
        CommandHandler(
            "start", with_user(lambda s, u, up, c, st: logic.start(s, u.telegram_id, ""))
        )
    )
    app.add_handler(CommandHandler("help", with_user(lambda s, u, up, c, st: logic.help_(u))))
    app.add_handler(
        CommandHandler("list", with_user(lambda s, u, up, c, st: logic.watchlist(s, u, clock())))
    )
    app.add_handler(
        CommandHandler("settings", with_user(lambda s, u, up, c, st: logic.settings(u)))
    )
    app.add_handler(
        CommandHandler(
            "dashboard",
            with_user(lambda s, u, up, c, st: _dashboard(s, u, clock())),
        )
    )
    for cmd in ADMIN_COMMANDS:
        app.add_handler(
            CommandHandler(
                cmd,
                with_user(
                    lambda s, u, up, c, st, cmd=cmd: logic.admin_command(s, u, cmd, list(c.args))
                ),
            )
        )
    app.add_handler(
        CallbackQueryHandler(
            with_user(
                lambda s, u, up, c, st: logic.callback(s, u, up.callback_query.data, st, clock())
            )
        )
    )
    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            with_user(
                lambda s, u, up, c, st: logic.text_message(
                    s, u, up.effective_message.text, st, clock()
                )
            ),
        )
    )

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
                        logic.Reply(msg.text, msg.buttons, msg.photo_url),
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


def _dashboard(session: Session, user, now: datetime) -> list[logic.Reply]:
    from lo2ta.hub.dashboard import dashboard_link_reply

    return dashboard_link_reply(session, user, now)
