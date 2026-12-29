"""Conservative, reproducible evidence extraction. No speculative attributes."""
import json
import re
from decimal import Decimal, InvalidOperation

from .inputs import many, tidy

UNITS_MM = {"mm": 1, "mmt": 1, "cm": 10, "cmt": 10, "in": 25.4,
            "inch": 25.4, "inches": 25.4, "inh": 25.4, '"': 25.4,
            "”": 25.4, "ft": 304.8, "fot": 304.8, "m": 1000, "mtr": 1000}
MEASURE = r'(?<![\w.,\-])(\d{1,5}(?:\.\d{1,4})?)\s*(inches\b|inch\b|in\b|cm\b|mm\b|ft\b|["”])'
OPEN = r'(?:(?:the )?(?:lid|handle|bale|lever)\s+(?:fully )?(?:open|raised)|open(?:ed)?\b)'
HEIGHT = [
    re.compile(MEASURE + r'\s*(?:high|tall|h\b|of clearance)?\s*(?:when |with |while )?' + OPEN, re.I),
    re.compile(r"(?:height\s*\(?(?:when |with )?" + OPEN + r"|(?:open|operating) height|"
               r"(?:with |when )" + OPEN + r")\)?\s*[,.:=–-]?\s*(?:(?:it |is |measures |height |requires |needs )+)?"
               + MEASURE, re.I),
]
RANGE = re.compile(r"\s*(?:[-–—]|to\b|through\b|or\b)\s*\d", re.I)
CONDITIONAL = re.compile(r"^[,: ]*(?:only\b|if\b|with\b|when\b|provided\b|unless\b|except\b|via\b|using\b|\?)", re.I)
MIC_NEG = re.compile(
    r"\b(?:mic(?:rophone)? (?:only works|works only|is only available) (?:over |via |on |in |with )?bluetooth"
    r"|(?:mic|microphone) (?:is )?(?:not (?:available|supported)|disabled|unavailable|does(?:n't| not) work) "
    r"(?:in wired mode|when wired|with (?:the |a )?(?:audio )?cable)"
    r"|(?:no|without) (?:a )?wired (?:mic|microphone)|wired (?:microphone|mic)(?: support)?\s*[:=]\s*(?:no|false))\b", re.I)
MIC_POS = re.compile(
    r"\b(?:wired (?:microphone|mic)(?: support)?\s*[:=]\s*(?:yes|true)"
    r"|(?:microphone|mic) (?:works|is supported) (?:in wired mode|when wired|over (?:the )?cable))\b", re.I)


def number(value):
    try:
        n = Decimal(str(value).strip())
        if n.is_finite() and abs(n.adjusted()) < 18:
            return n
    except (InvalidOperation, ValueError):
        pass
    return None


def numstr(n):
    return format(n.normalize(), "f") if n else "0"


def mm(n, unit):
    n = number(n)
    factor = UNITS_MM.get(str(unit).strip().lower())
    if n is not None and n > 0 and factor:
        return numstr(n * Decimal(str(factor))) + " mm"


def money(v, currency=None):
    if isinstance(v, dict):
        currency = v.get("currency", v.get("priceCurrency", currency))
        v = v.get("amount", v.get("value"))
    m = re.fullmatch(r"(\d{1,12}(?:\.\d{1,4})?)(?:\s+([A-Z]{3}))?", str(v).strip())
    if m:
        code = m[2] or str(currency or "").strip()
        if re.fullmatch("[A-Z]{3}", code):
            return numstr(Decimal(m[1])) + " " + code


def stock(v):
    key = re.sub(r"[^a-z]", "", str(v).split("/")[-1].lower())
    return {"instock": "in_stock", "outofstock": "out_of_stock", "preorder": "preorder",
            "backorder": "backorder", "soldout": "out_of_stock", "discontinued": "discontinued"}.get(key)


def boolean(v):
    if isinstance(v, bool) or str(v).lower() in ("yes", "no", "true", "false"):
        return "yes" if str(v).lower() in ("yes", "true") else "no"


def first(row, *keys):
    return next((row[k] for k in keys if row.get(k) not in (None, "", [], {})), None)


def as_json(value):
    if isinstance(value, str) and value.strip().startswith(("[", "{")):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def extract(row, channel, copy="", offer_id=None):
    facts, notes = {}, []

    def add(field, value, where, raw=None):
        if value is None or isinstance(value, (dict, list)):
            return
        value = tidy(value)
        if not value or value.lower() in ("unknown", "null", "none", "n/a", "nan"):
            return
        item = {"value": value[:250], "path": where}
        if raw is not None:
            item["evidence"] = tidy(raw)[:140]
        group = facts.setdefault(field, [])
        if item not in group and len(group) < 30:
            group.append(item)

    def prose(s, where):
        if not isinstance(s, str):
            return
        for part in s.splitlines():
            part = tidy(part).replace('""', '"')
            for pattern in HEIGHT:
                for hit in pattern.finditer(part):
                    before, after = part[max(0, hit.start()-28):hit.start()], part[hit.end():hit.end()+32]
                    if (re.search(r"\b(?:not|less than|under|over|up to|at least|about|approx)\s*$",
                                  before, re.I)
                            or RANGE.search(after) or re.match(r"\s*\?", after)
                            or re.search(r"\d\s*(?:in|cm|mm|inches|ft)?\s*(?:[-–—]|to)\s*$", before, re.I)):
                        continue
                    add("open_height", mm(hit[1], hit[2]), where, hit[0])
            for pattern, answer in [(MIC_NEG, "no"), (MIC_POS, "yes")]:
                for hit in pattern.finditer(part):
                    if re.search(r"(?:does|if|whether|know if|the fact that)\s+(?:the )?$",
                                 part[max(0, hit.start()-20):hit.start()], re.I):
                        continue
                    if not CONDITIONAL.search(part[hit.end():hit.end()+35]):
                        add("wired_mic", answer, where, hit[0])

    if channel == "copy":
        prose(copy, "page text")
        for line in copy.splitlines():
            price_line = re.fullmatch(r"(?:price|current price)\s*[:=]\s*(\d+(?:\.\d+)?\s+[A-Z]{3})", tidy(line), re.I)
            if price_line:
                add("price", money(price_line[1].upper()), "page text", line)
            stock_line = re.fullmatch(r"(?:availability|stock)\s*[:=]\s*(.+)", tidy(line), re.I)
            if stock_line:
                add("stock", stock(stock_line[1]), "page text", line)
        return facts, notes

    # Do not count a field from a different platform as a supported feed field.
    if channel == "openai":
        row = {k: v for k, v in row.items() if k in {
            "item_id", "id", "sku", "title", "description", "brand", "seller_name", "gtin", "mpn",
            "image_url", "url", "price", "sale_price", "availability", "shipping_price", "size", "material",
            "color", "condition", "dimensions", "length", "width", "height", "dimensions_unit",
            "listing_has_variations", "variant_dict", "group_id", "item_group_id", "return_policy",
            "return_window", "accepts_returns", "return_deadline_in_days", "review_count", "star_rating"}}
        if not row.get("group_id"):
            row["group_id"] = row.get("item_group_id")
    if channel == "google":
        row = {k: v for k, v in row.items() if k in {
            "id", "title", "structured_title", "structured_description", "description", "brand", "link",
            "image_link", "gtin", "mpn", "size", "material", "color", "condition", "price", "sale_price",
            "sale_price_effective_date", "availability", "question_and_answer", "product_highlight",
            "product_detail", "product_height", "product_width", "product_length"}}
    for dest, names in {
        "title": ("title", "name"), "brand": ("brand",), "seller": ("seller_name", "seller"),
        "gtin": ("gtin", "gtin8", "gtin12", "gtin13", "gtin14"),
        "mpn": ("mpn",), "color": ("color", "colour"), "size": ("size",),
        "material": ("material",), "condition": ("condition", "itemCondition"),
        "asin": ("asin", "ASIN"), "sku": ("item_id", "sku", "id"),
        "return_url": ("return_policy",), "image": ("image_url", "image_link", "image"),
        "url": ("url", "link"), "description": ("description",),
        "reviews": ("review_count",), "rating": ("star_rating",)
    }.items():
        key = next((k for k in names if row.get(k) is not None), None)
        if not key:
            continue
        for v in many(row[key])[:4]:
            if isinstance(v, dict):
                v = first(v, "name", "url", "contentUrl", "value")
            if dest == "condition":
                v = re.sub("condition$", "", str(v).split("/")[-1], flags=re.I).lower()
            add(dest, v, key)
            if dest in {"title", "description"}:
                prose(v, key)

    if channel == "google":
        for key in ("title", "description"):
            v = as_json(row.get("structured_" + key))
            if v and not row.get(key):
                val = v.get("content") if isinstance(v, dict) else str(v).split(":", 1)[-1]
                add(key, val, "structured_" + key)
                prose(val, "structured_" + key)

    rating = row.get("aggregateRating")
    if isinstance(rating, dict):
        add("rating", rating.get("ratingValue"), "aggregateRating.ratingValue")
        add("reviews", rating.get("reviewCount"), "aggregateRating.reviewCount")

    variants = as_json(row.get("variant_dict"))
    if isinstance(variants, dict):
        if channel == "openai" and not (boolean(row.get("listing_has_variations")) == "yes"
                and row.get("group_id") and row.get("group_id") != first(row, "item_id", "id", "sku")):
            notes.append("variant_dict lacks its required group or variation flag. OpenAI ignores these options.")
        else:
            for k, v in variants.items():
                if k.lower() in ("size", "color", "material"):
                    add(k.lower(), v, "variant_dict." + k)

    if channel == "instinct":
        for bullet in many(row.get("bullets")):
            prose(bullet, "bullets")
    offers = [x for x in many(row.get("offers")) if isinstance(x, dict)]
    if offer_id:
        offers = [x for x in offers if offer_id in (x.get("@id"), x.get("sku"), x.get("offer_id"), x.get("url"))]
        if len(offers) != 1:
            raise ValueError("Select exactly one offer using its @id, offer_id, SKU or URL.")
    if len(offers) > 1 or (offers and "AggregateOffer" in str(offers[0].get("@type"))):
        notes.append("Multiple or aggregate offers. Price and stock withheld. Select one offer or supply one exact listing.")
    else:
        offer = offers[0] if offers else row
        root = "offers." if offers else ""
        ccy = first(offer, "priceCurrency", "currency", "currency_code")
        price = money(offer.get("price"), ccy)
        sale = money(offer.get("sale_price"), ccy)
        if sale and price and sale[-3:] == price[-3:] and 0 < Decimal(sale[:-4]) < Decimal(price[:-4]):
            if offer.get("sale_price_effective_date") and channel == "google":
                notes.append("Time-limited Google sale. Check the active price at the observation time.")
                price = None
            else:
                add("price", sale, root + "sale_price")
                price = None
        elif offer.get("sale_price") is not None:
            notes.append("Check the sale price and currency against the regular price.")
        add("price", price, root + "price")
        add("stock", stock(offer.get("availability")), root + "availability", offer.get("availability"))
        if offers:
            add("url", offer.get("url"), "offers.url")
            seller = offer.get("seller")
            add("seller", seller.get("name") if isinstance(seller, dict) else seller, "offers.seller")
        returns = offer.get("hasMerchantReturnPolicy")
        if isinstance(returns, dict):
            cat = str(returns.get("returnPolicyCategory", "")).split("/")[-1]
            add("returns", {"MerchantReturnNotPermitted": "no", "MerchantReturnFiniteReturnWindow": "yes",
                            "MerchantReturnUnlimitedWindow": "yes"}.get(cat), "hasMerchantReturnPolicy")
            if cat == "MerchantReturnFiniteReturnWindow":
                add("return_days", returns.get("merchantReturnDays"), "hasMerchantReturnPolicy.merchantReturnDays")
        add("returns", boolean(offer.get("accepts_returns")), root + "accepts_returns")
        if boolean(offer.get("accepts_returns")) == "yes":
            add("return_days", first(offer, "return_window", "return_deadline_in_days"), root + "return window")
        add("shipping", money(offer.get("shipping_price"), ccy), root + "shipping_price")

    dims = as_json(row.get("dimensions"))
    for axis in ("width", "height", "length", "depth"):
        val = row.get(axis, row.get("product_" + axis))
        unit = row.get("dimensions_unit")
        where = axis
        if isinstance(dims, dict):
            val, unit, where = dims.get(axis), dims.get("unit"), "dimensions." + axis
        if isinstance(val, dict):
            unit = first(val, "unitCode", "unitText", "unit")
            val = val.get("value")
        elif isinstance(val, str) and (hit := re.fullmatch(MEASURE, val.strip(), re.I)):
            val, unit = hit[1], hit[2]
        add(axis, mm(val, unit), where, f"{val} {unit}")

    # Only extract values from data that this route can actually represent.
    if channel != "openai":
        for key in ("question_and_answer", "faq", "qa", "bullet_points", "product_highlight", "feature_bullets"):
            for entry in many(as_json(row.get(key))):
                if isinstance(entry, dict):
                    if channel == "google" and not entry.get("question"):
                        continue
                    prose(entry.get("answer"), key + ".answer")
                else:
                    if channel == "google" and key == "question_and_answer" and isinstance(entry, str):
                        # For delimited feeds only look at the answer, never the question.
                        prose(entry.partition(":")[2], key + ".answer")
                    else:
                        prose(entry, key)
        pairs = many(row.get("additionalProperty")) + many(row.get("product_detail"))
        for obj in pairs:
            if not isinstance(obj, dict):
                continue
            field = tidy(first(obj, "name", "attribute_name") or "")
            v = first(obj, "value", "attribute_value")
            u = first(obj, "unitText", "unitCode", "unit")
            if field.lower() in {"open height", "height with lid open", "height with handle open"}:
                add("open_height", mm(v, u), field, f"{v} {u}")
            elif field.lower() in {"wired microphone", "wired mic"}:
                add("wired_mic", boolean(v), field)
            elif field and re.fullmatch(r"[\w .-]{1,64}", field):
                add("spec." + field.lower().replace(" ", "_"), v, field)
            prose(f"{field}: {v} {u or ''}", "product detail")
    return facts, notes


def unique(facts, field):
    return sorted({item["value"] for item in facts.get(field, [])})
