from lo2ta.bot.app import build_application, markup


def test_markup_builds_callback_and_url_buttons():
    kb = markup([[{"text": "تابع", "data": "watch:1"}, {"text": "فتح", "url": "https://x.eg/p"}]])
    [[a, b]] = kb.inline_keyboard
    assert a.callback_data == "watch:1" and b.url == "https://x.eg/p"
    assert markup(None) is None


def test_application_registers_handlers(migrated_engine):
    from lo2ta.core.db import make_session_factory

    app = build_application("123456:TEST-token", make_session_factory(migrated_engine))
    assert sum(len(h) for h in app.handlers.values()) == 2  # text + callbacks -> logic.dispatch
    assert app.job_queue.get_jobs_by_name("outbox")
    assert app.job_queue.get_jobs_by_name("heartbeat")
