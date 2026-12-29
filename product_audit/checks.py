"""Platform rules are deliberately scoped. Routes describe possible data paths."""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from .facts import as_json, boolean, first, money, number, unique
from .inputs import many

ROUTES = json.loads(Path(__file__).with_name("routes.json").read_text(encoding="utf8"))


def gtin_ok(code):
    if not re.fullmatch(r"(?:[0-9]{8}|[0-9]{12,14})", code) or len(set(code)) == 1:
        return False
    return sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(code[::-1])) % 10 == 0


def url_ok(s):
    try:
        value = urlsplit(str(s))
        return value.scheme in {"http", "https"} and value.hostname and not value.username
    except ValueError:
        return False


def present(v):
    return v is not None and (v == 0 or bool(v)) and str(v).strip().lower() not in {"", "n/a", "null"}


def openai_checks(row, issues):
    for key, new in (("enable_search", "is_eligible_search"), ("enable_checkout", "is_eligible_checkout"),
                     ("return_window", "return_deadline_in_days"), ("item_id", "id"), ("item_id", "sku")):
        if key in row and new in row and row[key] != row[new]:
            issues.append(f"Conflicting columns. {key} takes precedence over {new}. Export one value.")
    for k in ("enable_search", "is_eligible_search", "listing_has_variations", "accepts_returns",
              "enable_checkout", "is_eligible_checkout", "is_ads_eligible"):
        if present(row.get(k)) and str(row[k]) not in ("true", "false") and not isinstance(row[k], bool):
            issues.append(f"Invalid {k}. Use a boolean or lowercase true/false.")
    search = first(row, "enable_search", "is_eligible_search")
    if boolean(search) == "no":
        issues.append("Search is disabled for this feed row. This also overrides checkout. Check the merchant's intent.")
    if row.get("availability") == "unknown":
        issues.append("Stock is explicitly unknown. Confirm sellable inventory for this variant.")
    elif row.get("availability") not in (None, "", "in_stock", "out_of_stock", "pre_order", "backorder"):
        issues.append("Invalid availability. Use in_stock, out_of_stock, pre_order, backorder or unknown.")
    countries = as_json(row.get("target_countries"))
    if countries and countries != ["US"] and countries != "US":
        issues.append("Confirm target_countries and market setup. The standard OpenAI upload targets the US.")
    if any(row.get(k) for k in ("question_and_answer", "qa", "faq", "reviews", "review", "additionalProperty")):
        issues.append("Raw FAQs, reviews and arbitrary page properties do not map to the standard feed. Move relevant facts into supported fields.")
    if row.get("condition") in ("refurbished", "used") and not row.get("description"):
        issues.append("Describe the condition of this used or refurbished offer.")
    if row.get("condition") and row["condition"] not in ("new", "refurbished", "used"):
        issues.append("Use new, used or refurbished for condition.")
    if any(k in row for k in ("sale_price_effective_date", "availability_date", "expiration_date", "sale_end_date")):
        issues.append("Uploaded dates do not schedule changes here. Update the actual price and stock when they change.")
    if row.get("dimensions") is not None:
        dims = as_json(row["dimensions"])
        axes = ("length", "width", "height")
        if (not isinstance(dims, dict) or dims.get("unit") not in ("in", "cm", "ft", "m", "mm")
                or sum((number(dims.get(k)) or 0) > 0 for k in axes) < 2
                or set(dims) - {*axes, "unit"}):
            issues.append("Check dimensions. Supply at least two positive axes and one supported unit.")
        if any(k in row for k in axes):
            issues.append("The dimensions object overrides single-axis columns. Remove stale duplicates.")
    elif any(k in row for k in ("length", "width", "height")) and not row.get("dimensions_unit"):
        issues.append("Set dimensions_unit for separate measurement columns.")
    if boolean(row.get("listing_has_variations")) == "yes":
        if not row.get("group_id") or row["group_id"] == first(row, "item_id", "id", "sku"):
            issues.append("Variants need a parent group_id distinct from the item's ID.")
        if not isinstance(as_json(row.get("variant_dict")), dict) or not as_json(row.get("variant_dict")):
            issues.append("Specify this variant's selected options in variant_dict.")
    days = first(row, "return_window", "return_deadline_in_days")
    if days is not None and (boolean(row.get("accepts_returns")) != "yes" or
                             not re.fullmatch(r"[1-9]\d*", str(days))):
        issues.append("A return window needs accepts_returns=true and a positive number of days.")
    if row.get("return_policy") and row.get("accepts_returns") is None:
        issues.append("A policy URL alone leaves return acceptance unspecified. Set accepts_returns.")
    if row.get("star_rating") is not None:
        rating = number(row["star_rating"])
        if rating is None or not 0 <= rating <= 5 or (number(row.get("review_count")) or 0) <= 0:
            issues.append("Pair a 0–5 product rating with a positive count for the same reviews.")


def google_checks(row, issues):
    if row.get("availability") not in (None, "", "in_stock", "out_of_stock", "preorder", "backorder"):
        issues.append("Use Google's in_stock, out_of_stock, preorder or backorder format.")
    if row.get("availability") in ("preorder", "backorder") and not row.get("availability_date"):
        issues.append("Add availability_date for preorder or backorder.")
    if row.get("title") and row.get("structured_title"):
        issues.append("Google uses title when both title fields are supplied. Send one appropriate field.")
    for key in ("structured_title", "structured_description"):
        obj = as_json(row.get(key))
        if isinstance(obj, dict) and not obj.get("content"):
            issues.append(f"{key} needs content. Use trained_algorithmic_media for generative AI text.")
    for entry in many(as_json(row.get("question_and_answer"))):
        if isinstance(entry, dict) and (not entry.get("question") or not entry.get("answer")):
            issues.append("Include both question and answer in every FAQ pair.")
            break
    if len(str(row.get("id", ""))) > 50:
        issues.append("Keep the product ID within 50 characters.")


def review(channel, row, facts):
    issues = []
    raw = dict(row)
    if channel == "openai":
        raw["item_id"] = first(row, "item_id", "id", "sku")
        openai_checks(row, issues)
    elif channel == "google":
        raw["title"] = first(row, "title", "structured_title")
        raw["description"] = first(row, "description", "structured_description")
        google_checks(row, issues)
    elif channel == "muse":
        if row.get("item_group_id") and not any(row.get(k) for k in ("color", "size", "variant_dict", "material")):
            issues.append("Check mapped variant options in the connected catalog.")
        if unique(facts, "stock") == ["out_of_stock"]:
            issues.append("This variant is out of stock. Verify catalog inventory with the connected partner.")
    elif channel == "instinct":
        asin = first(row, "asin", "ASIN")
        if asin and not re.fullmatch(r"[A-Z0-9]{10}", str(asin)):
            issues.append("Verify the 10-character ASIN on the exact Amazon listing.")
    if channel in ("openai", "google"):
        for k in (("url", "image_url") if channel == "openai" else ("link", "image_link")):
            if raw.get(k) and not url_ok(raw[k]):
                issues.append(f"{k} needs an absolute HTTP or HTTPS address.")
        if raw.get("price"):
            price = money(raw["price"])
            if not price or number(price.split()[0]) <= 0:
                issues.append("Use a positive amount with an uppercase currency code, for example 149.00 USD.")
        if not raw.get("gtin"):
            issues.append("Check whether a manufacturer GTIN exists. Omit unassigned codes. Never invent one.")
    if channel in ROUTES:
        fields = ROUTES[channel]["basic"]
        feed = channel in ("openai", "google")
        missing = [k for k in fields if not present((raw if feed else facts).get(k))]
        if missing:
            label = "Feed fields to check" if feed else "Listing fields to verify"
            issues.insert(0, label + " — " + ", ".join(missing) + ".")
    elif channel == "page":
        missing = [k for k in ("title", "brand", "image", "price", "stock") if not facts.get(k)]
        if missing:
            issues.append("Page data to verify — " + ", ".join(missing) + ".")
    for code in unique(facts, "gtin"):
        if not gtin_ok(code):
            issues.append("GTIN length or check digit fails. Check for lost leading zeros.")
    for k in ("color", "size", "material", "stock", "price", "open_height", "wired_mic", "gtin"):
        if len(unique(facts, k)) > 1:
            issues.append(f"Conflicting {k} values in this source. Verify the selected variant.")
    return issues


def differences(sources):
    conflicts = []
    for field in ("gtin", "mpn", "price", "stock", "size", "color", "material", "condition",
                  "height", "width", "depth", "length", "open_height", "wired_mic",
                  "returns", "return_days", "shipping"):
        values = {name: unique(src["facts"], field) for name, src in sources.items()
                  if src["facts"].get(field)}
        normalized = {v.casefold() for vals in values.values() for v in vals}
        if len(normalized) > 1:
            conflicts.append({"field": field, "values": values})
    return conflicts
