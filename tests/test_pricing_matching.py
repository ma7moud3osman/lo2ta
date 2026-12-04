from lo2ta.core.pricing import honesty, reference_price
from lo2ta.hub.matching import compare, extract_identity
from tests import factories as f


def test_reference_needs_enough_history(session):
    s = f.site(session)
    lst = f.listing(session, s, f.product(session))
    f.history_series(session, lst, [1000, 1000], start_days_ago=2)
    assert reference_price(lst.observations, f.NOW) is None
    f.obs(session, lst, 1000, days_ago=0.5)
    session.refresh(lst)
    assert reference_price(lst.observations, f.NOW) == 100_000


def test_real_discount_scores_high(session):
    s = f.site(session)
    lst = f.listing(session, s, f.product(session))
    f.history_series(session, lst, [1000] * 20, start_days_ago=21)
    current = f.obs(session, lst, 700, was_egp=1000)
    h = honesty(current, [o for o in lst.observations if o is not current], f.NOW)
    assert h.score == 100 and h.verdict == "real" and h.discount_pct == 30


def test_fake_discount_was_price_never_seen(session):
    s = f.site(session)
    lst = f.listing(session, s, f.product(session))
    f.history_series(session, lst, [1000] * 20, start_days_ago=21)
    current = f.obs(session, lst, 990, was_egp=1800)  # "45% off" that never existed
    h = honesty(current, [o for o in lst.observations if o is not current], f.NOW)
    assert "was_never_seen" in h.reasons and "not_below_usual" in h.reasons
    assert h.verdict == "fake"


def test_pre_sale_hike_is_penalised(session):
    s = f.site(session)
    lst = f.listing(session, s, f.product(session))
    f.history_series(session, lst, [1000] * 20 + [1400] * 5, start_days_ago=26)
    current = f.obs(session, lst, 950, was_egp=1400)
    h = honesty(current, [o for o in lst.observations if o is not current], f.NOW)
    assert "pre_sale_hike" in h.reasons
    assert h.score < 70


def test_cold_start_has_no_score(session):
    s = f.site(session)
    lst = f.listing(session, s, f.product(session))
    current = f.obs(session, lst, 900, was_egp=1500)
    h = honesty(current, [], f.NOW)
    assert h.score is None and h.verdict == "no_history"


def test_identity_from_store_titles():
    amazon = extract_identity(
        "Samsung Galaxy A56 5G, Android Smartphone, 256GB Storage, 8GB RAM, Awesome Graphite"
    )
    noon = extract_identity(
        "Galaxy A56 5G Dual SIM Awesome Graphite 8GB RAM 256GB - Middle East Version", "Samsung"
    )
    assert (amazon.brand, amazon.model, amazon.storage, amazon.ram) == (
        "samsung",
        "galaxya56",
        "256gb",
        "8gb",
    )
    assert (noon.brand, noon.model, noon.storage, noon.ram) == amazon_key(amazon)
    jumia = extract_identity('Samsung Galaxy A16 - 6.7" 128GB/4GB Dual SIM 4G Mobile Phone - Black')
    assert (jumia.model, jumia.storage, jumia.ram, jumia.color) == (
        "galaxya16",
        "128gb",
        "4gb",
        "black",
    )


def amazon_key(i):
    return (i.brand, i.model, i.storage, i.ram)


def test_compare_variants():
    a = extract_identity("Samsung Galaxy A56 5G 256GB 8GB RAM Graphite")
    b = extract_identity("Samsung Galaxy A56 5G 128GB 8GB RAM Graphite")
    c = extract_identity("Samsung Galaxy A56 5G 8GB RAM Graphite")
    d = extract_identity("Samsung Galaxy A56 5G 256GB 8GB RAM Graphite Renewed")
    assert compare(a, a) == "same"
    assert compare(a, b) == "different"
    assert compare(a, c) == "uncertain"
    assert compare(a, d) == "different"
    assert compare(a, extract_identity("Xiaomi Redmi Note 14 256GB")) == "different"


def test_grocery_unit_size():
    i = extract_identity("Juhayna Full Cream Milk 1 L x 6")
    assert (i.brand, i.unit_size, i.unit) == ("juhayna", 6000, "ml")


def test_cross_store_query_is_readable():
    from lo2ta.core.models import Product
    from lo2ta.hub.matching import apply_identity
    from lo2ta.hub.search import cross_store_query

    title = "Samsung Galaxy A56 5G, Android Smartphone, 256GB Storage, 8GB RAM"
    p = Product(title="")
    apply_identity(p, extract_identity(title), title, None)
    assert cross_store_query(p) == "samsung galaxy a56 256gb"


def test_search_relevance():
    from lo2ta.hub.search import _relevant

    q = "iPhone 17 Pro 256GB"
    assert _relevant(q, "Apple iPhone 17 Pro 256 GB Cosmic Orange 5G - Middle East Version")
    assert not _relevant(q, "Apple iPhone 17 Pro Max 1TB")
    assert not _relevant(q, "Apple iPhone 17 Pro Max (256 GB) - Silver")
    assert not _relevant(q, "Spigen case for iPhone 17 Pro 256GB")
    assert not _relevant("iphone 16", "Apple iPhone 160 Pro")


# Real pairs the bot used to ask about; each one has an obvious answer.
OBVIOUS = [
    # same phone, the store just writes RAM/storage/region differently
    (
        "Honor X5c Plus Dual SIM 4G 128GB/4GB - Midnight Black",
        "Honor X5c Plus 4G Dual SIM 4GB RAM 128GB Midnight Black - Middle East Version",
        "same",
    ),
    (
        "Infinix SMART 20 Mobile Phone with Charger 128GB/4GB-Shadow Black",
        "Infinix Smart 20 Dual SIM Shadow Black 8GB(4+4)RAM 128GB 4G LTE- Middle East Version",
        "same",
    ),
    (
        "Infinix Smart 20 4G (4+4/64) Mobile Phone - Shad.Black",
        "Infinix Smart 20 Dual SIM Shadow Black 8GB(4+4)RAM 64GB 4G LTE- Middle East Version",
        "same",
    ),
    # different colour
    (
        "Honor X5c Plus Dual SIM 4G 128GB/4GB - Ocean Cyan",
        "Honor X5c Plus 4G Dual SIM 4GB RAM 128GB Midnight Black - Middle East Version",
        "different",
    ),
    # different storage
    (
        "Infinix Smart 20 4G (4+4/128) Mobile Phone - Shad.Black",
        "Infinix Smart 20 Dual SIM Shadow Black 8GB(4+4)RAM 64GB 4G LTE- Middle East Version",
        "different",
    ),
    # different model (Note Edge vs Note 50s)
    (
        "Infinix Note Edge Dual SIM 5G 8GB - 256GB - Shadow Black",
        "Infinix Note 50 S Dual SIM Marine Drift 8+8GB RAM 256GB 5G - Middle East Version",
        "different",
    ),
    # international import vs official local version
    (
        "Apple iPhone 17 Pro Max 256GB (Nano SIM + eSIM) Deep Blue 5G - International Version",
        "Apple iPhone 17 Pro Max (256 GB) - Deep Blue with Face ID | Tax Paid | 2 Years Official Warranty",
        "different",
    ),
    (
        "Apple iPhone 17 Pro Max 256 GB Deep Blue 5G (Nano Sim & E-Sim ) - Middle East Version",
        "Apple iPhone 17 Pro Max (256 GB) - Deep Blue with Face ID | Tax Paid | 2 Years Official Warranty",
        "same",
    ),
]


def test_obvious_pairs_are_decided_without_asking():
    for a, b, expected in OBVIOUS:
        assert compare(extract_identity(a), extract_identity(b)) == expected, (a, b)


def test_memory_formats():
    cases = {
        "Infinix Smart 20 8GB(4+4)RAM 64GB": ("4gb", "64gb"),
        "Infinix Note 50 S 8+8GB RAM 256GB 5G": ("8gb", "256gb"),
        "Infinix Smart 20 4G (4+4/128) Mobile Phone": ("4gb", "128gb"),
        "Honor X5c Plus 128GB/4GB": ("4gb", "128gb"),
        "Infinix Note Edge 5G 8GB - 256GB": ("8gb", "256gb"),
        "Samsung Galaxy S25 Ultra 12GB/512GB": ("12gb", "512gb"),
        "Apple iPhone 17 Pro Max (256 GB)": (None, "256gb"),
    }
    for title, (ram, storage) in cases.items():
        i = extract_identity(title)
        assert (i.ram, i.storage) == (ram, storage), title


def test_colour_and_network_words():
    assert extract_identity("Xiaomi Redmi 15C 128GB 4GB Midnight Black").color == "black"
    assert extract_identity("Samsung Galaxy S25 Ultra 512GB Titanium Silver").color == "silver"
    assert extract_identity("Xiaomi Redmi Note 14 256GB").color is None  # "red" in "redmi"
    assert extract_identity("Infinix Note 50 5G 256GB").unit_size is None  # 5G is not grams
    assert extract_identity("Juhayna Full Cream Milk 1 L x 6").color is None


# Found by comparing ~3,000 real Amazon/noon/Jumia titles pairwise (2026-12-04).
MORE = [
    # accessories and bundles never match the phone they mention
    (
        "Armor Nano Glass anti fingerprint (Matte) For Samsung Galaxy A56",
        "Samsung Galaxy A56 5G Dual SIM Awesome Pink 8GB RAM 256GB - Middle East Version",
        "different",
    ),
    (
        "Samsung 43-inch Mini LED Full HD Smart TV, UA43M60HAUXEG + Samsung Galaxy A17 5G, 8GB RAM, 256GB",
        "Samsung Galaxy A17 5G, Android Smartphone, 256GB Storage, 8GB RAM, Black",
        "different",
    ),
    # colours the old list missed, joined and shaded colours
    ("Apple iPhone 18 Pro Max 256GB Burgundy", "Apple iPhone 18 Pro Max 256GB Black", "different"),
    (
        "Samsung Galaxy A56 5G Dual SIM Awesome LightGray 8GB RAM 256GB - Middle East Version",
        "Samsung Galaxy A56 Dual SIM 5G 8GB - 256GB - Awesome Graphite",
        "different",
    ),
    (
        "Samsung Galaxy S25 FE 512GB Storage, 8GB RAM, Jetblack",
        "Samsung Galaxy S25 FE 8GB 512GB JETBlack",
        "same",
    ),
    # RAM written as "8G Ram" / "8G+256G"
    (
        "Samsung Galaxy A56 5G Dual SIM Awesome Graphite 12GB RAM 256GB - Middle East Version",
        "Samsung Galaxy A56 Dual SIM 5G 8G Ram 256GB - Awesome Graphite",
        "different",
    ),
    (
        "XIAOMI REDMI Note 17 4G Smartphone 8G+256G Black",
        "Xiaomi Redmi Note 17 Dual SIM 4G Black 6GB RAM 256GB - Middle East Version",
        "different",
    ),
    # versions: 4G/5G, Wi-Fi/5G tablet, SIM layout, LTE/GPS watch, watch size
    (
        "Samsung Galaxy A17 Dual SIM 4G Gray 8GB RAM 256GB",
        "Samsung Galaxy A17 Dual SIM Gray 8GB 256GB 5G",
        "different",
    ),
    (
        "Samsung Galaxy Tab S10 FE Silver 12GB RAM 256GB 5G - Middle East Version",
        "Samsung Galaxy Tab S10 FE Silver 12GB RAM 256GB Wifi - Middle East Version",
        "different",
    ),
    (
        "Samsung Galaxy S25 Ultra Dual SIM Titanium Black 12GB RAM 256GB 5G",
        "Samsung Galaxy S25 Ultra ,5G, 12GB, 256GB , single SIM, Titanium Black",
        "different",
    ),
    (
        "Apple iPhone 18 Pro 256GB (Nano SIM + eSIM) Black 5G",
        "Apple iPhone 18 Pro 256GB (eSIM only) Black 5G",
        "different",
    ),
    (
        "Samsung Galaxy Watch8 Classic Smartwatch, 46mm, White, LTE",
        "Samsung Galaxy Watch 8 Classic 46mm (Middle East Version) GPS Smartwatch",
        "different",
    ),
    (
        "Samsung Galaxy Watch8 Smartwatch 40mm LTE",
        "Samsung Galaxy Watch 8 44mm LTE Smartwatch",
        "different",
    ),
    # models: tablets, Note order, appliance codes with prefixes, screen sizes
    (
        "Samsung Galaxy Tab S10 FE Silver 12GB RAM 256GB 5G",
        "Samsung Galaxy Tab S10 FE+ Silver 12GB RAM 256GB 5G",
        "different",
    ),
    (
        "XIAOMI REDMI 17 Smartphone, 6GB RAM + 256GB",
        "Xiaomi Redmi 17 Note Dual SIM Black 6GB RAM 256GB 4G",
        "different",
    ),
    (
        "SHARP Split Air Conditioner 1.5 HP Cool Inverter White AH-XP12BME",
        "Sharp Split Air Conditioner 1.5 HP Cool - Heat Inverter White AY-XP12BME",
        "different",
    ),
    (
        "Samsung 55-inch Mini LED 4K Smart TV, HDR10+, UA55M70HAUXEG (2026)",
        "Samsung 65-inch Mini LED 4K Smart TV, HDR10+, UA65M70HAUXEG (2026)",
        "different",
    ),
    (
        "TORNADO Refrigerator Inverter No Frost 351 Liter Black RF-45FTV-BK",
        "TORNADO  Refrigerator Inverter No Frost 351 Liter Black RF-45FTV-BK",
        "same",
    ),
    (
        "Samsung Galaxy Tab S10 FE+ 13.1in 128GB WiFi Tablet US Version, Gray",
        "Samsung Galaxy Tab S10 FE Plus Gray 8GB RAM 128GB Wifi - Middle East Version",
        "different",
    ),
    # gifts and "built for" don't turn a device into an accessory
    (
        "Xiaomi Redmi 17 Dual SIM Black 6GB RAM 256GB 4G With Free Xiaomi Power Bank Lite",
        "XIAOMI REDMI 17 Smartphone, 6GB RAM + 256GB, Black",
        "same",
    ),
]


def test_more_real_pairs():
    for a, b, expected in MORE:
        assert compare(extract_identity(a), extract_identity(b)) == expected, (a, b)
    assert not extract_identity(
        "Apple iPad Air 11-inch M3 Built for Apple Intelligence, 128GB"
    ).extra
