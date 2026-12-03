"""Supabase mode: shared chat state, the Mac heartbeat and the GitHub `tick`."""

from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select

from lo2ta.bot import logic
from lo2ta.bot.send import TelegramApi, beat, bot_is_live, drain_outbox
from lo2ta.core.db import make_session_factory
from lo2ta.core.models import Outbox, Watch
from lo2ta.hub.tick import tick
from tests import factories as f

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


class FakeTelegram:
    """Answers Bot API calls like Telegram does; records what was sent."""

    def __init__(self, updates=None):
        self.updates = list(updates or [])
        self.calls = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        import json

        method = request.url.path.rsplit("/", 1)[-1]
        body = json.loads(request.content or b"{}")
        self.calls.append((method, body))
        if method == "getUpdates":
            offset = body.get("offset")
            result = [u for u in self.updates if offset is None or u["update_id"] >= offset]
            if offset is not None:
                self.updates = result
            return httpx.Response(200, json={"ok": True, "result": result})
        return httpx.Response(200, json={"ok": True, "result": True})

    def sent(self):
        return [b for m, b in self.calls if m in ("sendMessage", "sendPhoto")]


def api_for(fake) -> TelegramApi:
    return TelegramApi("123:T", httpx.Client(transport=httpx.MockTransport(fake)))


def test_chat_state_survives_between_processes(session):
    u = f.user(session)
    p = f.product(session)
    session.commit()
    logic.dispatch(session, u.telegram_id, "A", NOW, callback_data=f"watch:{p.id}")
    session.commit()
    # A different process (e.g. the GitHub tick) answers the next message.
    [r] = logic.dispatch(session, u.telegram_id, "A", NOW + timedelta(minutes=1), text="9000")
    assert "9,000 ج.م" in r.text
    assert session.scalars(select(Watch)).one().target_price_piasters == 900_000
    assert logic.load_state(session, u.telegram_id).data == {}


def test_dispatch_routes_commands(session):
    u = f.user(session)
    session.commit()
    assert logic.dispatch(session, u.telegram_id, "A", NOW, text="/help@lo2ta_bot")
    assert "فارغة" in logic.dispatch(session, u.telegram_id, "A", NOW, text="/list")[0].text
    assert logic.dispatch(session, 999, "X", NOW, text="hi")  # unknown user gets the refusal


def test_heartbeat(session):
    assert not bot_is_live(session, NOW)
    beat(session, NOW)
    assert bot_is_live(session, NOW + timedelta(minutes=4))
    assert not bot_is_live(session, NOW + timedelta(minutes=6))


def test_tick_answers_and_sends_only_when_mac_bot_is_offline(migrated_engine):
    factory = make_session_factory(migrated_engine)
    with factory() as s:
        u = f.user(s)
        s.add(Outbox(chat_id=u.telegram_id, text="لقطة!", buttons=[[{"text": "x", "data": "y"}]]))
        beat(s, NOW - timedelta(minutes=1))
        s.commit()
        tid = u.telegram_id
    update = {
        "update_id": 7,
        "message": {"chat": {"id": tid}, "text": "/help", "from": {"id": tid, "first_name": "A"}},
    }

    fake = FakeTelegram([update])
    out = tick(factory, api_for(fake), clock=lambda: NOW)
    assert out["bot_live"] and fake.calls == []  # the Mac answers; GitHub stays out of its way

    out = tick(factory, api_for(fake), clock=lambda: NOW + timedelta(minutes=10))
    assert out["updates"] == 1 and out["sent"] == 1
    texts = [b["text"] for b in fake.sent()]
    assert "لقطة!" in texts and len(texts) == 2
    assert fake.updates == []  # confirmed, so not delivered twice
    with factory() as s:
        assert s.scalars(select(Outbox)).one().sent_at is not None


def test_outbox_failure_is_retried_later(session):
    session.add(Outbox(chat_id=1, text="x"))
    session.commit()

    def broken(request):
        return httpx.Response(400, json={"ok": False, "description": "chat not found"})

    api = TelegramApi("1:T", httpx.Client(transport=httpx.MockTransport(broken)))
    assert drain_outbox(session, api, NOW) == 0
    msg = session.scalars(select(Outbox)).one()
    assert msg.sent_at is None and msg.attempts == 1 and "chat not found" in msg.last_error
