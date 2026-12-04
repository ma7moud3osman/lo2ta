"""How products look in Telegram (lo2ta.hub.display, cards, watchlist pages)."""

from datetime import UTC, datetime

from lo2ta.bot import logic
from lo2ta.hub.display import display_name, link, spec_line, visible_length
from tests import factories as f

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def test_short_names():
    cases = {
        "Samsung Galaxy A56 5G, Android Smartphone, 256GB Storage, 8GB RAM, Awesome Graphite": "Samsung Galaxy A56",
        "Apple iPhone 17 Pro Max (256 GB) - Cosmic Orange with Face ID | Tax Paid": "Apple iPhone 17 Pro Max",
        "XIAOMI REDMI Note 17 4G Smartphone 8G+256G Sky Teal": "Xiaomi Redmi Note 17",
        "Crystal Sunflower Oil, 2.2 Liter": "Crystal Sunflower Oil",
        "Logitech MX Master 3S Bluetooth Edition Black": "Logitech MX Master 3S Bluetooth Edition Black",
        "sandisk 1TB Extreme Portable SSD -High-speed transfers with up to 1050MB/s": "Sandisk 1TB Extreme Portable SSD",
    }
    for title, name in cases.items():
        assert display_name(title) == name, title


def test_spec_lines():
    assert spec_line("Samsung Galaxy A56 5G 8GB RAM 256GB Awesome Graphite", None, "ar") == (
        "8GB · 256GB · Graphite · 5G"
    )
    assert spec_line("Crystal Sunflower Oil, 2.2 Liter", None, "ar") == "2.2 لتر"
    assert spec_line("Lipton Yellow Label Black Tea, 100 Bags", None, "ar") == "100 قطعة"


def test_store_text_is_escaped():
    assert link('https://x.eg/p?a=1&b="2"', "A<b>") == (
        '<a href="https://x.eg/p?a=1&amp;b=&quot;2&quot;">A&lt;b&gt;</a>'
    )
    assert visible_length('<b>x</b> <a href="https://very.long/url">y</a> &amp;') == 5


def test_watchlist_pages_with_images(session):
    u = f.user(session)
    s = f.site(session)
    for n in range(7):
        p = f.product(session, title=f"Samsung Galaxy A{n + 10} 5G 8GB RAM 128GB <Black>")
        lst = f.listing(
            session,
            s,
            p,
            url=f"https://www.jumia.com.eg/{n}.html",
            image_url=f"https://img.eg/{n}.jpg",
        )
        f.obs(session, lst, 10000 + n, days_ago=0.01)
        f.watch(session, u, p)
    session.commit()
    page1 = logic.watchlist(session, u, NOW)
    assert len(page1) == 6  # five products + the page message
    first = page1[0]
    assert first.html and first.photo_url == "https://img.eg/0.jpg"
    assert first.text.startswith("<b>1. Samsung Galaxy A10</b>") and "&lt;" not in first.text
    assert '<a href="https://www.jumia.com.eg/0.html">Jumia</a>' in first.text
    nav = page1[-1]
    assert "صفحة 1 من 2" in nav.text and [b["data"] for b in nav.buttons[0]] == ["list:2"]
    page2 = logic.callback(session, u, "list:2", logic.State(), NOW)
    assert len(page2) == 3 and page2[0].text.startswith("<b>6.")
    assert [b["data"] for b in page2[-1].buttons[0]] == ["list:1"]
    card = logic.callback(session, u, page1[0].buttons[0][0]["data"], logic.State(), NOW)[0]
    assert card.html and card.photo_url and "<b>المواصفات</b>" in card.text
    assert card.buttons[1][1]["data"].startswith("unwatch:")  # watched: alert price + stop
