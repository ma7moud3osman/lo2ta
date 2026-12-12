"""Further stores. Tier-1 stores beyond Amazon/noon/Jumia start on the generic structured-data
adapter under their own name; a dedicated adapter replaces one only if the generic one fails
on it (spec §7.2: the list is finalised by checking which stores are reachable)."""

from lo2ta.adapters.base import Adapter
from lo2ta.adapters.generic import GenericAdapter
from lo2ta.adapters.platforms import (
    HtmlCardStore,
    LinkCardStore,
    Magento2Store,
    OdooStore,
    OpenCartStore,
    PrestaShopStore,
    ShopifyStore,
    WooHtmlStore,
    WooStore,
)
from lo2ta.adapters.stores import BtechAdapter, ElnourAdapter, SigmaAdapter


def _store(
    name: str, display: str, domain: str, search_path: str | None = None, **flags
) -> Adapter:
    cls = type(
        f"{name.title().replace('_', '')}Adapter",
        (GenericAdapter,),
        {
            "name": name,
            "display_name": display,
            "generic": False,
            "domains": (domain, f"www.{domain}"),
            "base_url": f"https://www.{domain}",
            "search_path": search_path,
            **flags,
        },
    )
    return cls()


def _on(platform: type[Adapter], name: str, display: str, host: str, **extra) -> Adapter:
    """A store on a known e-commerce platform; `host` is where the shop answers (www or not)."""
    bare = host.removeprefix("www.")
    cls = type(
        f"{name.title().replace('_', '')}Adapter",
        (platform,),
        {
            "name": name,
            "display_name": display,
            "domains": (bare, f"www.{bare}"),
            "base_url": f"https://{host}",
            **extra,
        },
    )
    return cls()


# Egyptian computer and tech stores (found and checked 2026-12-12; owner's decision: search every
# Egyptian tech store, for every watch). Search works per platform, see `platforms.py`.
TECH_STORES: list[Adapter] = [
    # Shopify
    _on(ShopifyStore, "compumarts", "CompuMarts", "www.compumarts.com"),
    _on(ShopifyStore, "kimo_store", "Kimo Store", "kimostore.net"),
    _on(ShopifyStore, "ahw", "Arab Hardware", "ahw.store"),
    _on(ShopifyStore, "alarabiya_computer", "Al Arabiya Computer", "alarabiya-computer.com"),
    _on(ShopifyStore, "shiko_store", "ShikoStore", "shikostore.com"),
    _on(ShopifyStore, "quantum_tech", "Quantum Technology", "quantumtechnologyeg.com"),
    _on(ShopifyStore, "venom_tech", "Venom Technology", "venomtecheg.com"),
    _on(ShopifyStore, "smartshop_it", "Smart Shop", "smartshop-it.com"),
    _on(ShopifyStore, "elyamama", "Elyamama Store", "elyamamastore.com"),
    _on(ShopifyStore, "ennap", "Ennap", "ennap.com"),
    _on(ShopifyStore, "compu_data_center", "Compu Data Center", "compudatacenter.com"),
    _on(ShopifyStore, "dokkan_tech", "DokkanTech", "www.dokkantech.com"),
    _on(ShopifyStore, "dar_elcomputer", "Dar El Computer", "dar-elcomputer.com"),
    _on(ShopifyStore, "pclap", "PC Lap", "pclap.net"),
    _on(ShopifyStore, "zstations", "Z-Station", "zstations.com"),
    _on(ShopifyStore, "moreshopping", "More Shopping", "moreshopping.com"),
    _on(ShopifyStore, "shamy_stores", "Shamy Stores", "shamystores.com"),
    _on(ShopifyStore, "tradeline", "Tradeline", "tradelinestores.com"),
    _on(ShopifyStore, "smartkoshk", "Smartkoshk", "smartkoshk.com"),
    _on(ShopifyStore, "xprs", "XPRS", "myxprs.com"),
    _on(ShopifyStore, "nyvrix", "Nyvrix", "www.nyvrix.com"),
    _on(ShopifyStore, "delta_computer", "Delta Computer", "delta-computer.net"),
    # WooCommerce (Store API)
    _on(WooStore, "alfrensia", "Alfrensia", "alfrensia.com"),
    _on(WooStore, "uptodate", "Up To Date", "uptodate.store"),
    _on(WooStore, "elhamd_store", "Elhamd Store", "elhamdstore.com"),
    _on(WooStore, "softlink", "SoftLink", "softlink-eg.com"),
    _on(WooStore, "compu_nile", "Compu Nile", "compunilestore.com"),
    _on(WooStore, "albadr_laptop", "Albadr Laptop", "albadrlaptop.com"),
    _on(WooStore, "trademark", "TradeMark", "trademark-eg.com"),
    _on(WooStore, "static_eg", "Static-EG", "static-eg.com"),
    _on(WooStore, "tpc_store", "TPC Store", "tpc-store.com"),
    _on(WooStore, "solid_hardware", "SolidHardware", "solidhardware.store"),
    _on(WooStore, "evotech", "Evo Tech", "evotecheg.com"),
    _on(WooStore, "egycomputers", "Egycomputers", "egycomputers.com"),
    _on(WooStore, "compu_fast", "Compu Fast", "compu-fast.com"),
    _on(WooStore, "venus_tech", "Venus Tech", "venus.tech"),
    _on(WooStore, "baraka_computer", "Baraka Computer", "barakacomputer.net"),
    _on(WooStore, "elhandasiya", "El Handasiya", "elhandasiya.com"),
    _on(WooStore, "three_m_tech", "3M Technology", "3m-tecnology.com"),
    _on(WooStore, "compuart", "CompuArt", "compuartstore.com"),
    _on(WooStore, "hw_egypt", "Hardware Egypt", "hw-egypt.com"),
    _on(WooStore, "compumark", "CompuMark", "compumarkeg.com"),
    _on(WooStore, "elmasrya_tech", "El-Masrya Tech", "elmasryatech.com"),
    _on(WooStore, "hardware_market", "Hardware Market", "hardwaremarket.net"),
    _on(WooStore, "highend_tec", "High End Technology", "highendtec.com"),
    _on(WooStore, "techmart", "Techmart", "techmartme.com"),
    _on(WooStore, "ventarix", "Ventarix", "ventarix.net"),
    _on(WooStore, "miami_center", "Miami Center", "miamicenters.com"),
    _on(WooStore, "gc_hardware", "GC Hardware", "gc-hardware.net"),
    _on(WooStore, "geeks_store", "Geeks Store", "geeksstoreeg.com"),
    _on(WooStore, "compu_station", "Compu-Station", "compu-station.com"),
    _on(WooStore, "downtown_store", "DownTown", "downtownstore.net"),
    _on(WooHtmlStore, "mjk_laptop", "MJK Laptop", "mjklaptop.com"),
    # OpenCart
    _on(OpenCartStore, "elbadr", "El Badr Group", "elbadrgroupeg.store"),
    _on(OpenCartStore, "elnekhely", "Elnekhely Technology", "www.elnekhelytechnology.com"),
    _on(OpenCartStore, "maximum_hardware", "Maximum Hardware", "maximumhardware.store"),
    _on(OpenCartStore, "highend_store", "HighEnd Egypt", "highendstore.net"),
    _on(OpenCartStore, "games_world", "Games World Egypt", "www.gamesworldegypt.com"),
    # Magento 2, Odoo, PrestaShop
    _on(
        Magento2Store,
        "east_asia",
        "East Asia",
        "www.eastasiaeg.com",
        search_path="/en/catalogsearch/result/?q={q}",
    ),
    _on(OdooStore, "abc_shop", "ABC Shop", "www.abcshop-eg.com"),
    _on(OdooStore, "gamma", "Gamma", "gammaegy.com"),
    _on(OdooStore, "quality_eg", "Quality Egypt", "qualityeg.com"),
    _on(PrestaShopStore, "compuscience", "Compuscience", "compuscience.com.eg"),
    # Custom Next.js shops: product links + prices in the server-rendered HTML
    _on(
        LinkCardStore,
        "build_tech",
        "Build Technology",
        "buildtechnology.net",
        search_path="/search?q={q}",
        product_href=r"/product/",
    ),
    _on(
        LinkCardStore,
        "pc_tech",
        "PC Tech",
        "pctech-eg.com",
        search_path="/search?q={q}",
        product_href=r"/products/",
    ),
    _on(
        LinkCardStore,
        "puzzle_tech",
        "PuZzLe Technology",
        "puzzle-technology.com",
        search_path="/search/{q}",
        product_href=r"/product/",
    ),
    _on(
        LinkCardStore,
        "trojan",
        "Trojan Stores",
        "trojanstores.com",
        search_path="/search?q={q}",
        product_href=r"/shop/",
    ),
    # Results drawn by the page's scripts: read in a real browser
    _on(
        LinkCardStore,
        "saudi_tech",
        "Saudi Technology",
        "sauditechnolgy.com",
        search_path="/search?q={q}",
        product_href=r"/products/",
        needs_browser=True,
        wait_for_selector="a[href*='/products/']",
    ),
    _on(
        LinkCardStore,
        "star_computer",
        "Star Computer Market",
        "starcomputermarket.com",
        search_path="/search?q={q}",
        product_href=r"/products/",
        needs_browser=True,
        wait_for_selector=".product-price",
    ),
    # Their own sites
    SigmaAdapter(),
    ElnourAdapter(),
]

# Search pages of these stores carry no structured data (checked 2026-12-03), so they take part
# in product links and deal scans only; cross-store search needs a dedicated adapter per store.
ADAPTERS: list[Adapter] = [
    GenericAdapter(),
    # Electronics & appliances
    BtechAdapter(),
    _on(Magento2Store, "two_b", "2B", "2b.com.eg", search_path="/en/catalogsearch/result/?q={q}"),
    # Raya: Nuxt shop with partner sellers; results drawn by scripts (read in a browser).
    _on(
        HtmlCardStore,
        "raya",
        "Raya Shop",
        "www.rayashop.com",
        search_path="/en/search/{q}?search={q}",
        needs_browser=True,
        marketplace=True,
        wait_for_selector="article.ProductCardPlpGrid",
        card_selector="article.ProductCardPlpGrid",
        title_selectors=(".ProductCardPlpGrid__Name",),
        price_selectors=(".ProductCardPlpGrid__Price .text-primary-500",),
        old_price_selectors=(".ProductCardPlpGrid__Price .line-through",),
    ),
    # Dream 2000's Shopify search answers only under its /en/ locale (417 otherwise).
    _on(
        ShopifyStore,
        "dream2000",
        "Dream 2000",
        "dream2000.com",
        search_path="/en" + ShopifyStore.search_path,
    ),
    _store(
        "carrefour_eg",
        "Carrefour Egypt",
        "carrefouregypt.com",
        needs_browser=True,
        needs_residential_ip=True,
        marketplace=False,
    ),
    # Grocery
    _store("breadfast", "Breadfast", "breadfast.com"),
    _store("spinneys_eg", "Spinneys", "spinneys-egypt.com"),
    # Fashion
    _store("defacto_eg", "DeFacto", "defacto.com.eg"),
    _store("max_eg", "Max Fashion", "maxfashion.com"),
    *TECH_STORES,
]
