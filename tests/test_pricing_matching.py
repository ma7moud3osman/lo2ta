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
        "galaxya565g",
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
    assert cross_store_query(p) == "samsung galaxy a56 5g 256gb"


def test_search_relevance():
    from lo2ta.hub.search import _relevant

    q = "iPhone 17 Pro 256GB"
    assert _relevant(q, "Apple iPhone 17 Pro 256 GB Cosmic Orange 5G - Middle East Version")
    assert not _relevant(q, "Apple iPhone 17 Pro Max 1TB")
    assert not _relevant(q, "Apple iPhone 17 Pro Max (256 GB) - Silver")
    assert not _relevant(q, "Spigen case for iPhone 17 Pro 256GB")
    assert not _relevant("iphone 16", "Apple iPhone 160 Pro")
