"""Join by product identity, then evaluate each source independently."""
import json
import operator
import re

from .checks import ROUTES, differences, review
from .facts import extract, first, mm, money, number, unique
from .inputs import feed_rows, ids, local, page_data, select, tidy

OPS = {"eq": operator.eq, "lt": operator.lt, "lte": operator.le,
       "gt": operator.gt, "gte": operator.ge}
DIMENSIONS = ("height", "width", "length", "depth", "open_height")
MONEY = ("price", "shipping")
TESTS = {
    "stock": ("Can I buy this exact option from stock?", "eq", "in_stock"),
    "price": ("What is the current item price and currency?", "show", None),
    "shipping": ("What shipping charge is listed?", "show", None),
    "returns": ("Are returns accepted for this item?", "eq", "yes"),
    "return_days": ("How many days do I have to return it?", "show", None),
    "wired_mic": ("Can I use the headset microphone through a cable?", "eq", "yes"),
    "open_height": ("How tall is it with the lid open?", "show", None),
}
HELP = {
    "open_height": "Measure from counter to the highest point with the lid fully raised. Keep closed height separate.",
    "wired_mic": "Verify mic input on the wired connection. A cable and a Bluetooth mic alone cannot establish this.",
    "price": "Check currency, sale timing and the exact seller and variant.",
    "stock": "Verify current quantity for this exact option before publishing stock status.",
    "shipping": "Verify the destination and service. A blank charge is unknown. Get the final quote at checkout.",
    "returns": "Confirm item-level exclusions, acceptance and when the return window starts.",
    "return_days": "State the duration and exceptions for this variant.",
}


def question(field, prompt, op="show", value=None):
    if not isinstance(prompt, str) or not prompt.strip() or not isinstance(field, str) or not field:
        raise ValueError("Each question needs a prompt and a fact field.")
    if op != "show" and (not isinstance(op, str) or op not in OPS or value is None):
        raise ValueError("Use show, eq, lt, lte, gt or gte with a value.")
    if op != "show":
        if field in DIMENSIONS:
            m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(in|mm|cm|m|ft)", str(value))
            value = mm(m[1], m[2]) if m else None
            if not value:
                raise ValueError("Supply a positive length, for example 15 in or 400 mm.")
        elif field in MONEY:
            value = money(value)
            if not value:
                raise ValueError("Specify the target and currency, for example 200 USD.")
        elif op != "eq" and number(value) is None:
            raise ValueError("Use eq for facts other than quantities.")
    return {"field": field, "prompt": prompt, "op": op, "value": value}


def outcome(q, facts):
    """Unknown is distinct from a verified mismatch. Never compare unlike units."""
    items = unique(facts, q["field"])
    if len(items) > 1:
        return {"state": "Conflict", "value": " / ".join(items)}
    if not items:
        return {"state": "Unknown", "value": ""}
    val = items[0]
    if q["op"] == "show":
        return {"state": "Found", "value": val}
    a, b = val, str(q["value"])
    if q["field"] in (*DIMENSIONS, *MONEY):
        if a.split()[-1] != b.split()[-1]:
            return {"state": "Unknown", "value": val + " · unit mismatch"}
        a, b = a.split()[0], b.split()[0]
    if number(a) is not None and number(b) is not None:
        a, b = number(a), number(b)
    elif q["op"] == "eq":
        a, b = a.casefold(), b.casefold()
    else:
        return {"state": "Unknown", "value": val}
    return {"state": "Meets" if OPS[q["op"]](a, b) else "Fails", "value": val}


def questions_for(row, sources, clearance=None, budget=None, tests=None):
    checks = []
    if tests:
        data = json.loads(local(tests))
        if not isinstance(data, list) or not data or not all(isinstance(v, dict) for v in data):
            raise ValueError("Supply a nonempty JSON list of question objects.")
        for item in data:
            checks.append(question(item.get("field"), item.get("prompt"),
                                   item.get("op", "show"), item.get("value")))
    if clearance:
        checks.append(question("open_height", f"Can I fully open it under {clearance} of clearance?",
                               "lte", clearance))
    if budget:
        checks.append(question("price", f"Is the item under {budget} before shipping and tax?", "lt", budget))
    title = " ".join(str(row.get(k, "")) for k in ("title", "name", "category", "product_category"))
    fields = []
    if re.search("headphone|earbud|headset|earphone", title, re.I) or any(
            s["facts"].get("wired_mic") for s in sources.values()):
        fields.append("wired_mic")
    if re.search("brewer|coffee|espresso|kettle", title, re.I) or any(
            s["facts"].get("open_height") for s in sources.values()):
        fields.append("open_height")
    for key in fields + ["price", "stock", "shipping", "returns", "return_days"]:
        if not any(q["field"] == key for q in checks):
            checks.append(question(key, *TESTS[key]))
    for q in checks:
        q["answers"] = {key: outcome(q, src["facts"]) for key, src in sources.items()}
        q["tip"] = HELP.get(q["field"], "Verify the exact attribute and publish it with the correct unit.")
    return checks


def source(row, key, label, copy="", offer_id=None):
    facts, warnings = extract(row, key, copy, offer_id)
    issues = warnings + review(key, row, facts)
    return {"label": label, "facts": facts, "issues": issues}


# A crosswalk shows possible mappings. It never manufactures an uploaded feed.
FIELD_MAP = {
    "openai": {"item_id": "sku", "image_url": "image", "seller_name": "seller", "availability": "stock"},
    "google": {"id": "sku", "link": "url", "image_link": "image", "availability": "stock"},
    "muse": {}, "instinct": {},
}


def preview(channel, route, page):
    mapping = {}
    for key in route["basic"]:
        field = FIELD_MAP[channel].get(key, key)
        vals = unique(page, field)
        if len(vals) == 1:
            mapping[key] = {"field": field, "value": vals[0]}
    return {"candidate_fields": mapping, "unverified_fields": [k for k in route["basic"] if k not in mapping]}


def audit(product, *, sku=None, offer=None, feeds=None, linked=None,
          clearance=None, budget=None, tests=None):
    rows, copy, warnings, label = page_data(str(product))
    row = select(rows, sku)
    sources = {"page": source(row, "page", label, offer_id=offer)}
    if copy and len(rows) == 1:
        sources["copy"] = source({}, "copy", "Page text", copy=copy)
    elif copy:
        warnings.append("Shared page text excluded because several products or variants are present.")
    feeds, linked = feeds or {}, linked or {}
    for key, route in ROUTES.items():
        if not feeds.get(key):
            if linked.get(key):
                raise ValueError(f"Pass the {key} export with its explicit ID.")
            continue
        try:
            record = select(feed_rows(feeds[key]), linked.get(key), row)
        except ValueError as e:
            raise ValueError(f"{route['label']}: {e}") from e
        if linked.get(key):
            warnings.append(f"{route['label']} linked by your explicit ID. Confirm the variant and market.")
        sources[key] = source(record, key, route["label"])
    conflicts = differences(sources)
    tests_run = questions_for(row, sources, clearance, budget, tests)
    actions = []
    for conflict in conflicts:
        actions.append("Reconcile " + conflict["field"].replace("_", " ") +
                       " across sources for the same SKU, market and time before changing the data.")
    for q in tests_run:
        seen = [k for k, a in q["answers"].items() if a["state"] in {"Meets", "Fails", "Found"}]
        if not seen:
            actions.append(q["tip"])
        elif (any(a["state"] == "Fails" for a in q["answers"].values())
              and not any(c["field"] == q["field"] for c in conflicts)):
            actions.append(f"Possible poor fit — {q['prompt']} State the limitation or point buyers to a suitable alternative.")
        missing = [ROUTES[k]["label"] for k, a in q["answers"].items()
                   if k in ROUTES and a["state"] == "Unknown" and not a["value"]]
        if seen and missing and q["field"] not in {"shipping", "returns", "return_days"}:
            names = ", ".join(sources[k]["label"] for k in seen)
            actions.append(f"Check {q['field'].replace('_', ' ')} in {', '.join(missing)}. Evidence found in {names}.")
    return {"version": "1.0", "title": tidy(first(row, "name", "title") or "Untitled product")[:180],
            "identifiers": sorted(ids(row)), "warnings": warnings, "sources": sources,
            "questions": tests_run, "conflicts": conflicts, "actions": list(dict.fromkeys(actions)),
            "routes": {k: {**route, "checked": k in sources,
                           **preview(k, route, sources["page"]["facts"])} for k, route in ROUTES.items()}}
