# Bot message mockups (plan step 7)

Real renders from the code (`lo2ta/hub/cards.py`, `lo2ta/core/i18n.py`). The owner asked to build
without waiting for approval (2026-12-03), so these document what was built; change the
wording in `lo2ta/core/i18n.py`.

## Add by link → offers card

```
[product photo]
🛒 Samsung Galaxy A56 5G, 256GB Storage, 8GB RAM, Awesome Graphite

1. noon — 24,857 ج.م (بدلًا من 26,666 ج.م)
2. Amazon Egypt · بائع خارجي — 25,300 ج.م (بدلًا من 26,000 ج.م)
3. Jumia — 25,999 ج.م · غير متوفر

مصداقية الخصم: 85/100 — خصم حقيقي
أقل سعر تم رصده: 24,500 ج.م (noon، 2026-11-28)

[👁 تابع] [📈 سجل السعر]
[فتح]
```

## Watch → target price

```
تمت الإضافة إلى قائمة المتابعة. أرسل السعر المستهدف بالجنيه (أرقام فقط)، أو اضغط «بدون سعر مستهدف».
[بدون سعر مستهدف]

> 23500
تم تحديد السعر المستهدف: 23,500 ج.م. سيصلك تنبيه فور الوصول إليه.
```

## Watchlist (/list)

```
👁 قائمة المتابعة

1. Samsung Galaxy A56 5G 256GB
   الآن: 24,857 ج.م (noon) · المستهدف: 23,500 ج.م

[✏️ المستهدف #1] [✖ إيقاف #1] [📈 سجل السعر]
```

## Target reached / new lowest price (personal)

```
🎯 تم الوصول للسعر المستهدف!
Samsung Galaxy A56 5G 256GB

noon: 23,400 ج.م
السعر المستهدف: 23,500 ج.م
[فتح]
```

```
📉 أقل سعر جديد!
Samsung Galaxy A56 5G 256GB

Amazon Egypt · بائع خارجي: 24,100 ج.م
أقل سعر سابق: 24,500 ج.م
```

## Shared لقطة (first-party / trusted sellers only)

```
🔥 لقطة — إلكترونيات وموبايلات
Tornado Air Conditioner 1.5 HP Cool Only

B.TECH: 18,999 ج.م (بدلًا من 27,999 ج.م)
أقل من سعره المعتاد بنسبة 28% (26,400 ج.م)
مصداقية الخصم: 90/100 — خصم حقيقي
[فتح] [👁 تابع]
```

## Search by name

```
🔎 iPhone 17 Pro 256GB

1. Apple iPhone 17 Pro (256 GB) - Deep Blue
   Amazon Egypt 85,500 ج.م · noon 86,100 ج.م
2. Apple iPhone 17 Pro (256 GB) - Cosmic Orange
   Amazon Egypt 85,500 ج.م
[#1] [#2]
```

## Match question (to the user who searched, or to the admin for discovery)

```
هل هذا نفس المنتج؟

أ: Samsung Galaxy A56 5G 256GB, Local Version (Amazon Egypt)
ب: Galaxy A56 5G 256GB - Middle East Version (noon)
[نفس المنتج] [مختلف]
```

## Daily digest (20:00 Cairo)

```
🗞 ملخص العروض اليومي — 2026-12-03

• Philips Air Fryer XL
  Amazon Egypt · بائع خارجي: 3,499 ج.م — أقل من المعتاد بنسبة 14% · أقل سعر على الإطلاق

متاجر جديدة أُضيفت تلقائيًا: shop-example.com.eg
```

## Settings (/settings)

```
الإعدادات
اللغة: العربية
تنبيهات العروض المشتركة: مفعّلة
الفئات: إلكترونيات وموبايلات، أجهزة منزلية، سوبرماركت، ملابس وأحذية
[English]
[إيقاف التنبيهات المشتركة]
[✅ إلكترونيات وموبايلات] [✅ أجهزة منزلية] [✅ سوبرماركت] [✅ ملابس وأحذية]
```
