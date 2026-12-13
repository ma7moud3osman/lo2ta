"""User-facing strings: English + professional Egyptian Arabic (owner's localization rules)."""

MESSAGES: dict[str, dict[str, str]] = {
    # --- access ---------------------------------------------------------------------------
    "not_allowed": {
        "en": "This bot is private. Send your Telegram ID to the admin to get access:\n{telegram_id}",
        "ar": "هذا البوت خاص. أرسل رقم تليجرام الخاص بك إلى المسؤول لتفعيل حسابك:\n{telegram_id}",
    },
    "welcome": {
        "en": "Welcome to Lo2ta.\n\nSend a product link from any supported store, or type a product "
        "name, and I will show you its prices across stores.\n\n/list — your watchlist\n"
        "/settings — alerts and language\n/help — help",
        "ar": "مرحبًا بك في لقطة.\n\nأرسل رابط منتج من أي متجر مدعوم، أو اكتب اسم المنتج، "
        "وسأعرض لك أسعاره في المتاجر المختلفة.\n\n/list — قائمة المتابعة\n"
        "/settings — التنبيهات واللغة\n/help — المساعدة",
    },
    "help": {
        "en": "• Send a product link → prices, discount honesty and lowest price ever.\n"
        "• Type a product name → search across stores.\n"
        "• Tap «Watch» to track it and set a target price.\n"
        "• /list — your watchlist  • /settings — alerts and language\n"
        "• «Third-party seller» means a marketplace seller, not the store itself.",
        "ar": "• أرسل رابط منتج ← الأسعار ومصداقية الخصم وأقل سعر وصل له.\n"
        "• اكتب اسم منتج ← بحث في كل المتاجر.\n"
        "• اضغط «تابع» لمتابعته وتحديد سعر مستهدف.\n"
        "• /list — قائمة المتابعة  • /settings — التنبيهات واللغة\n"
        "• «بائع خارجي» يعني بائعًا على المنصة، وليس المتجر نفسه.",
    },
    # --- add by link / search ------------------------------------------------------------
    "fetching": {
        "en": "Fetching prices… this can take a few minutes.",
        "ar": "جارٍ جلب الأسعار… قد يستغرق ذلك بضع دقائق.",
    },
    "searching": {
        "en": "Searching all stores for «{query}»… results will arrive shortly.",
        "ar": "جارٍ البحث عن «{query}» في كل المتاجر… ستصلك النتائج خلال دقائق.",
    },
    "store_not_supported": {
        "en": "This store is not supported yet. I added it to the review list.",
        "ar": "هذا المتجر غير مدعوم بعد، وتمت إضافته إلى قائمة المراجعة.",
    },
    "fetch_failed": {
        "en": "I could not read prices from this page right now. I will keep trying.",
        "ar": "تعذّر قراءة الأسعار من هذه الصفحة الآن، وستتم إعادة المحاولة تلقائيًا.",
    },
    "no_results": {
        "en": "No results found for «{query}».",
        "ar": "لا توجد نتائج لـ «{query}».",
    },
    "out_of_stock": {"en": " · out of stock", "ar": " · غير متوفر"},
    "third_party": {"en": " · third-party seller", "ar": " · بائع خارجي"},
    "excludes_import_fees": {
        "en": " · price excludes shipping and customs",
        "ar": " · السعر بدون الشحن والجمارك",
    },
    "excludes_taxes": {
        "en": " · incl. shipping, excludes taxes",
        "ar": " · شامل الشحن، بدون الضرائب",
    },
    "includes_import_fees": {
        "en": " · incl. shipping and customs",
        "ar": " · شامل الشحن والجمارك",
    },
    "includes_estimated_import_fees": {
        "en": " · incl. estimated shipping and customs",
        "ar": " · شامل الشحن والجمارك التقديرية",
    },
    "honesty_line": {
        "en": "Discount honesty: {score}/100 — {verdict}",
        "ar": "مصداقية الخصم: {score}/100 — {verdict}",
    },
    "verdict_real": {"en": "real discount", "ar": "خصم حقيقي"},
    "verdict_doubtful": {"en": "doubtful", "ar": "مشكوك فيه"},
    "verdict_fake": {"en": "likely fake", "ar": "غالبًا وهمي"},
    "verdict_no_history": {"en": "not enough history", "ar": "لا يوجد سجل كافٍ"},
    "btn_watch": {"en": "👁 Watch", "ar": "👁 تابع"},
    "btn_history": {"en": "📈 History", "ar": "📈 سجل السعر"},
    # --- watch / target ------------------------------------------------------------------
    "watch_added": {
        "en": "Added to your watchlist. Send the target price in EGP (numbers only), "
        "or tap «No target».",
        "ar": "تمت الإضافة إلى قائمة المتابعة. أرسل السعر المستهدف بالجنيه (أرقام فقط)، "
        "أو اضغط «بدون سعر مستهدف».",
    },
    "btn_no_target": {"en": "No target", "ar": "بدون سعر مستهدف"},
    "target_set": {
        "en": "Target set to {price}. I will alert you as soon as it is reached.",
        "ar": "تم تحديد السعر المستهدف: {price}. سيصلك تنبيه فور الوصول إليه.",
    },
    "target_cleared": {
        "en": "Watching without a target. You will be alerted on new lowest prices.",
        "ar": "تتم المتابعة بدون سعر مستهدف، وسيصلك تنبيه عند تسجيل أقل سعر جديد.",
    },
    "invalid_price": {
        "en": "Please send a valid price in EGP, numbers only (e.g. 18500).",
        "ar": "يرجى إرسال سعر صحيح بالجنيه، أرقام فقط (مثال: 18500).",
    },
    "watchlist_empty": {
        "en": "Your watchlist is empty. Send a product link to start.",
        "ar": "قائمة المتابعة فارغة. أرسل رابط منتج للبدء.",
    },
    "watch_target": {"en": " · Target: {price}", "ar": " · المستهدف: {price}"},
    "no_price_yet": {"en": "no price yet", "ar": "لا يوجد سعر بعد"},
    "ask_target": {
        "en": "Send the new target price in EGP for:\n{title}",
        "ar": "أرسل السعر المستهدف الجديد بالجنيه لـ:\n{title}",
    },
    "watch_stopped": {"en": "Stopped watching: {title}", "ar": "\u200fتم إيقاف متابعة: {title}"},
    # --- product display (Telegram HTML; see lo2ta.hub.display) -------------------------
    "card_specs": {"en": "Specs", "ar": "المواصفات"},
    "card_prices": {"en": "Prices by store", "ar": "الأسعار في المتاجر"},
    "card_price_line": {
        "en": "{rank}. {store}{seller_note} — <b>{price}</b>{was}{stock}",
        "ar": "\u200f{rank}. {store}{seller_note}: <b>{price}</b>{was}{stock}",
    },
    "card_was": {"en": " <s>{price}</s>", "ar": " <s>{price}</s>"},
    "card_lowest": {
        "en": "Lowest price we recorded: {price} at {store} on {date}",
        "ar": "\u200fأقل سعر سجّلناه: {price} في {store} يوم {date}",
    },
    "card_honesty": {
        "en": "Discount honesty: {score}/100 — {verdict}",
        "ar": "مصداقية الخصم: {score}/100 — {verdict}",
    },
    "card_honesty_none": {
        "en": "Discount honesty: calculated after a few days of tracking",
        "ar": "مصداقية الخصم: تُحسب بعد بضعة أيام من المتابعة",
    },
    "card_more_stores": {"en": "+ {n} more offers", "ar": "\u200f+ {n} عروض أخرى"},
    "btn_open_best": {
        "en": "🔗 Open the cheapest offer ({store})",
        "ar": "🔗 افتح أرخص عرض ({store})",
    },
    "btn_open_store": {"en": "🔗 Open in {store}", "ar": "🔗 افتح في {store}"},
    "btn_details": {"en": "Details", "ar": "التفاصيل"},
    "btn_unwatch": {"en": "Stop watching", "ar": "إلغاء المتابعة"},
    "btn_set_target": {"en": "🎯 Set alert price", "ar": "🎯 حدد سعر التنبيه"},
    "list_item_price": {
        "en": "Now: <b>{price}</b> — {store}",
        "ar": "السعر الآن: <b>{price}</b> — {store}",
    },
    "list_item_target": {"en": "Alert price: {price}", "ar": "سعر التنبيه: {price}"},
    "list_nav": {
        "en": "<b>Your watchlist</b> · {count} products · page {page} of {pages}",
        "ar": "<b>قائمة المتابعة</b> · {count} منتجًا · صفحة {page} من {pages}",
    },
    "btn_next": {"en": "Next ›", "ar": "‹ التالي"},
    "btn_prev": {"en": "‹ Previous", "ar": "السابق ›"},
    "spec_ram": {"en": "RAM", "ar": "الرام"},
    "spec_storage": {"en": "Storage", "ar": "المساحة"},
    "spec_color": {"en": "Colour", "ar": "اللون"},
    "spec_network": {"en": "Network", "ar": "الشبكة"},
    "spec_sim": {"en": "SIM", "ar": "الشريحة"},
    "spec_size": {"en": "Size", "ar": "المقاس"},
    "spec_version": {"en": "Version", "ar": "النسخة"},
    "spec_condition": {"en": "Condition", "ar": "الحالة"},
    "spec_weight": {"en": "Weight", "ar": "الوزن"},
    "spec_volume": {"en": "Volume", "ar": "الحجم"},
    "spec_count": {"en": "Quantity", "ar": "العدد"},
    "region_international": {"en": "International (imported)", "ar": "دولية (مستوردة)"},
    "region_middle_east": {"en": "Middle East", "ar": "الشرق الأوسط"},
    "region_local": {"en": "Official, local warranty", "ar": "رسمية بضمان محلي"},
    "sim_esim": {"en": "eSIM only", "ar": "eSIM فقط"},
    "sim_single": {"en": "Single SIM", "ar": "شريحة واحدة"},
    "sim_dual": {"en": "Dual SIM", "ar": "شريحتان"},
    "cond_refurbished": {"en": "Refurbished", "ar": "مجدد"},
    "unit_kg": {"en": "kg", "ar": "كجم"},
    "unit_g": {"en": "g", "ar": "جم"},
    "unit_l": {"en": "L", "ar": "لتر"},
    "unit_ml": {"en": "ml", "ar": "مل"},
    "unit_pc": {"en": "pieces", "ar": "قطعة"},
    "unit_in": {"en": "inch", "ar": "بوصة"},
    "unit_hp": {"en": "HP", "ar": "حصان"},
    "unit_mm": {"en": "mm", "ar": "مم"},
    # --- alerts --------------------------------------------------------------------------
    "alert_target": {
        "en": "🎯 <b>Your alert price was reached</b>\n\n<b>{title}</b>{specs}\n\n"
        "Now: <b>{price}</b> — {store}{seller_note}\nYour alert price: {target}",
        "ar": "🎯 <b>تم الوصول إلى سعر التنبيه</b>\n\n<b>{title}</b>{specs}\n\n"
        "السعر الآن: <b>{price}</b> — {store}{seller_note}\nسعر التنبيه: {target}",
    },
    "alert_all_time_low": {
        "en": "📉 <b>New lowest price</b>\n\n<b>{title}</b>{specs}\n\n"
        "Now: <b>{price}</b> — {store}{seller_note}\nPrevious lowest: {prev}",
        "ar": "📉 <b>أقل سعر جديد</b>\n\n<b>{title}</b>{specs}\n\n"
        "السعر الآن: <b>{price}</b> — {store}{seller_note}\nأقل سعر سابق: {prev}",
    },
    "alert_lo2ta_header": {
        "en": "🔥 <b>Lo2ta — {category}</b>\n\n",
        "ar": "🔥 <b>لقطة — {category}</b>\n\n",
    },
    "alert_watch_header": {
        "en": "🔎 <b>Watching: {name}</b>\n\n",
        "ar": "🔎 <b>متابعة: {name}</b>\n\n",
    },
    "alert_body": {
        "en": "<b>{title}</b>{specs}\n\nNow: <b>{price}</b>{was} — {store}\n{reason}\n{honesty}",
        "ar": "<b>{title}</b>{specs}\n\n\u200fالسعر الآن: <b>{price}</b>{was} — {store}\n{reason}\n{honesty}",
    },
    "reason_under_max": {
        "en": "Under your limit ({max})",
        "ar": "أقل من حدك ({max})",
    },
    "reason_below_reference": {
        "en": "{pct}% below its usual price ({ref})",
        "ar": "أقل من سعره المعتاد بنسبة {pct}% ({ref})",
    },
    "reason_below_others": {
        "en": "{pct}% cheaper than the next store ({other}: {other_price})",
        "ar": "أرخص من أقرب متجر بنسبة {pct}% ({other}: {other_price})",
    },
    "reason_price_error": {
        "en": "Possible pricing error: {pct}% below its usual price ({ref})",
        "ar": "احتمال خطأ في التسعير: أقل من سعره المعتاد بنسبة {pct}% ({ref})",
    },
    "reason_all_time_low": {
        "en": "The lowest price we have recorded for it",
        "ar": "أقل سعر سجّلناه لهذا المنتج",
    },
    "new_stores": {
        "en": "New store added automatically: {stores}",
        "ar": "متجر جديد أُضيف تلقائيًا: {stores}",
    },
    # --- matching ------------------------------------------------------------------------
    "confirm_match": {
        "en": "Is this the same product?\n\nA: {a}\nB: {b}",
        "ar": "هل هذا نفس المنتج؟\n\nأ: {a}\nب: {b}",
    },
    "btn_same": {"en": "Same product", "ar": "نفس المنتج"},
    "btn_different": {"en": "Different", "ar": "مختلف"},
    "match_saved": {"en": "Saved, thank you.", "ar": "تم الحفظ، شكرًا."},
    # --- settings ------------------------------------------------------------------------
    "settings": {
        "en": "Settings\nLanguage: {language}\nShared deal alerts: {shared}\nCategories: {cats}",
        "ar": "الإعدادات\nاللغة: {language}\nتنبيهات العروض المشتركة: {shared}\nالفئات: {cats}",
    },
    "on": {"en": "on", "ar": "مفعّلة"},
    "off": {"en": "off", "ar": "متوقفة"},
    "btn_lang": {"en": "العربية", "ar": "English"},
    "btn_toggle_shared": {"en": "Turn shared alerts {state}", "ar": "{state} التنبيهات المشتركة"},
    "turn_on": {"en": "on", "ar": "تفعيل"},
    "turn_off": {"en": "off", "ar": "إيقاف"},
    "cat_electronics": {"en": "Electronics & mobiles", "ar": "إلكترونيات وموبايلات"},
    "cat_appliances": {"en": "Home appliances", "ar": "أجهزة منزلية"},
    "cat_grocery": {"en": "Supermarket", "ar": "سوبرماركت"},
    "cat_fashion": {"en": "Fashion & shoes", "ar": "ملابس وأحذية"},
    "dashboard_link": {
        "en": "Your dashboard link (valid for 24 hours):\n{url}",
        "ar": "رابط لوحة المتابعة الخاصة بك (صالح لمدة 24 ساعة):\n{url}",
    },
    "dashboard_unavailable": {
        "en": "The dashboard address is not configured yet.",
        "ar": "لم يتم إعداد عنوان لوحة المتابعة بعد.",
    },
    "buy_or_wait": {
        "en": "🧭 Advice: {advice}",
        "ar": "🧭 التوصية: {advice}",
    },
    "advice_buy": {
        "en": "buy now — this is at or near its lowest price",
        "ar": "اشترِ الآن — السعر عند أقل مستوى له أو قريب منه",
    },
    "advice_wait_season": {
        "en": "wait — prices usually drop during {season} (in about {days} days)",
        "ar": "انتظر — الأسعار تنخفض عادةً في {season} (بعد حوالي {days} يومًا)",
    },
    "advice_wait_high": {
        "en": "wait — the price is {pct}% above its usual level",
        "ar": "انتظر — السعر أعلى من مستواه المعتاد بنسبة {pct}%",
    },
    "advice_neutral": {
        "en": "fair price — no strong reason to wait",
        "ar": "سعر مناسب — لا يوجد سبب قوي للانتظار",
    },
    # --- admin ---------------------------------------------------------------------------
    "admin_only": {"en": "Admin only.", "ar": "هذا الأمر للمسؤول فقط."},
    "user_added": {"en": "User {telegram_id} added.", "ar": "تمت إضافة المستخدم {telegram_id}."},
    "user_removed": {
        "en": "User {telegram_id} removed.",
        "ar": "تم إيقاف المستخدم {telegram_id}.",
    },
    "zone_set": {"en": "Delivery zone set to {zone}.", "ar": "تم تحديد منطقة التوصيل: {zone}."},
    "trusted_added": {
        "en": "Trusted seller added: {seller} on {domain}.",
        "ar": "تمت إضافة بائع موثوق: {seller} على {domain}.",
    },
    "usage": {"en": "Usage: {usage}", "ar": "طريقة الاستخدام: {usage}"},
    "status": {
        "en": "Status\nWorkers: {workers}\nPending tasks: {pending}\nStores: {sites}",
        "ar": "الحالة\nالعمال: {workers}\nالمهام المنتظرة: {pending}\nالمتاجر: {sites}",
    },
}

SEASONS = {
    "white_friday": {"en": "White Friday", "ar": "الجمعة البيضاء"},
    "ramadan": {"en": "Ramadan", "ar": "رمضان"},
    "eleven_eleven": {"en": "11.11", "ar": "عروض 11.11"},
    "back_to_school": {"en": "back-to-school season", "ar": "موسم العودة للمدارس"},
}

CURRENCY = {"en": "EGP", "ar": "ج.م"}


def t(key: str, lang: str = "ar", **kwargs) -> str:
    entry = MESSAGES[key]
    text = entry.get(lang) or entry["en"]
    return text.format(**kwargs) if kwargs else text


def fmt_number(piasters: int) -> str:
    """A price without the currency: '28,826'."""
    pounds = piasters / 100
    return f"{pounds:,.0f}" if pounds >= 100 or pounds == int(pounds) else f"{pounds:,.2f}"


def fmt_price(piasters: int | None, lang: str = "ar") -> str:
    if piasters is None:
        return "—"
    num = fmt_number(piasters)
    return f"{num} {CURRENCY['ar']}" if lang == "ar" else f"EGP {num}"


def category_name(category: str, lang: str = "ar") -> str:
    return t(f"cat_{category}", lang)
