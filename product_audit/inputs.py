"""Bounded local files and public HTTPS pages. Never execute page scripts."""
import csv
import http.client
import io
import ipaddress
import json
import re
import socket
import ssl
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit

MAX_BYTES = 6 * 1024 * 1024
MAX_ROWS = 25_000
REDIRECTS = {301, 302, 303, 307, 308}


def read_bounded(stream):
    data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("Input exceeds 6 MiB. Export just the product rows you need.")
    return data


def local(path):
    with Path(path).open("rb") as f:
        return read_bounded(f).decode("utf-8-sig")


def destination(url):
    parts = urlsplit(url)
    if (parts.scheme != "https" or not parts.hostname or parts.username is not None
            or parts.port not in (443, None) or "%" in parts.hostname
            or "\\" in parts.netloc or any(ord(c) < 33 for c in url)):
        raise ValueError("Use a public HTTPS product URL without credentials on port 443.")
    host = parts.hostname.encode("idna").decode("ascii")
    answers = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    if not answers:
        raise ValueError("No addresses found for the host.")
    for answer in answers:
        addr = ipaddress.ip_address(answer[4][0])
        if (not addr.is_global or addr.is_multicast or addr.is_reserved or
                getattr(addr, "ipv4_mapped", None) or getattr(addr, "sixtofour", None)
                or getattr(addr, "teredo", None)):
            raise ValueError("Only public Internet destinations are supported.")
    return host, answers[0], urlunsplit(("", "", parts.path or "/", parts.query, ""))


def fetch(url):
    """Connect to the resolved address and keep the original hostname for TLS."""
    context = ssl.create_default_context()
    for _ in range(5):
        host, (family, kind, proto, _, addr), target = destination(url)
        connection = http.client.HTTPSConnection(host, context=context, timeout=12)
        try:
            with socket.socket(family, kind, proto) as raw:
                raw.settimeout(12)
                raw.connect(addr)
                connection.sock = context.wrap_socket(raw, server_hostname=host)
                connection.request("GET", target, headers={
                    "User-Agent": "AgenticCommerceAudit/1.0 (single page check)",
                    "Accept": "text/html,application/ld+json,application/json,text/plain",
                    "Accept-Encoding": "identity",
                })
                with connection.getresponse() as resp:
                    if resp.status in REDIRECTS and resp.getheader("Location"):
                        url = urljoin(url, resp.getheader("Location"))
                        continue
                    if resp.status != 200:
                        raise ValueError(f"HTTP {resp.status}. Supply saved HTML or product JSON.")
                    if resp.headers.get_content_type() not in {
                        "text/html", "application/xhtml+xml", "application/ld+json",
                        "application/json", "text/plain"
                    }:
                        raise ValueError("Unexpected content type. Supply saved HTML or JSON.")
                    charset = resp.headers.get_content_charset() or "utf-8-sig"
                    try:
                        return read_bounded(resp).decode(charset, "replace"), url
                    except LookupError as error:
                        raise ValueError("Unknown page encoding. Save as UTF-8.") from error
        finally:
            connection.close()
    raise ValueError("Too many redirects. Supply the final product URL.")


def tidy(value):
    return " ".join(str(value).split())


def many(val):
    return val if isinstance(val, list) else ([] if val is None else [val])


class Page(HTMLParser):
    """Keep structured data and page copy separate. Main content is preferred."""
    def __init__(self):
        super().__init__()
        self.blocked = []
        self.scripts, self.warnings = [], []
        self.copy, self.main, self.headings, self.meta = [], [], [], {}
        self.in_main = self.h1 = False
        self.ld = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script" and not self.blocked:
            if (attrs.get("type") or "").split(";")[0].strip().lower() == "application/ld+json":
                self.ld = []
        if tag in {"script", "style", "noscript", "template", "svg", "nav", "footer", "title"}:
            self.blocked.append(tag)
        if self.blocked:
            return
        if tag == "meta":
            name = attrs.get("property") or attrs.get("name")
            if name and attrs.get("content"):
                self.meta[name.lower()] = tidy(attrs["content"])
        if tag in ("p", "div", "br", "li", "tr", "section", "h1", "h2", "h3", "dd", "dt"):
            self.copy.append("\n")
            if self.in_main:
                self.main.append("\n")
        if tag == "main":
            self.in_main = True
        if tag == "h1":
            self.h1 = True

    def handle_data(self, data):
        if self.ld is not None:
            self.ld.append(data)
        elif not self.blocked and tidy(data):
            self.copy.append(tidy(data))
            if self.in_main:
                self.main.append(tidy(data))
            if self.h1:
                self.headings.append(tidy(data))

    def handle_endtag(self, tag):
        if tag == "script" and self.ld is not None:
            try:
                self.scripts.append(json.loads("".join(self.ld).strip()))
            except ValueError:
                self.warnings.append("A JSON-LD block could not be read. Validate its JSON.")
            self.ld = None
        if self.blocked and tag == self.blocked[-1]:
            self.blocked.pop()
        if tag == "main":
            self.in_main = False
        if tag == "h1":
            self.h1 = False


def kind(record, name):
    return any(str(typ).rstrip("/").rsplit("/", 1)[-1].split(":")[-1] == name
               for typ in many(record.get("@type")))


def products(data):
    """Extract products in arrays, @graph, mainEntity and ProductGroup.hasVariant."""
    nodes = []

    def visit(x):
        if isinstance(x, dict):
            nodes.append(x)
            for child in x.values():
                visit(child)
        elif isinstance(x, list):
            for child in x:
                visit(child)

    visit(data)
    refs = {n["@id"]: n for n in nodes if isinstance(n.get("@id"), str) and len(n) > 1}

    def expand(x):
        if not isinstance(x, dict):
            return x
        return {**refs.get(str(x.get("@id")), {}), **x}

    def offers(row):
        out = dict(row)
        if "offers" in row:
            out["offers"] = [expand(o) for o in many(row["offers"])]
        if "brand" in row:
            out["brand"] = expand(row["brand"])
        return out

    children, rows = set(), []
    for n in nodes:
        if not kind(n, "ProductGroup"):
            continue
        for raw in many(n.get("hasVariant")):
            if not isinstance(raw, dict):
                continue
            item = expand(raw)
            if not any(k in item for k in ("name", "sku", "offers", "gtin", "url")):
                continue
            children.add(id(raw))
            children.add(id(refs.get(str(item.get("@id")))))
            # Never inherit another variant's price, stock, GTIN or measurements.
            attrs = {k: n[k] for k in ("brand", "category", "name", "productGroupID") if k in n}
            rows.append(offers({**attrs, **item}))
    for n in nodes:
        if id(n) not in children and (kind(n, "Product") or kind(n, "IndividualProduct")):
            rows.append(offers(n))
    return rows


def decode_rows(text, suffix=".json"):
    if suffix in {".csv", ".tsv"}:
        reader = csv.DictReader(io.StringIO(text), delimiter="\t" if suffix == ".tsv" else ",", strict=True)
        if not reader.fieldnames or len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError("Give every feed column a unique header.")
        rows = []
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f"Wrong column count at row {reader.line_num}.")
            rows.append({k: v.strip() for k, v in row.items() if v.strip()})
    elif suffix in {".jsonl", ".ndjson"}:
        rows = [json.loads(line) for line in text.splitlines() if line.strip()]
    else:
        data = json.loads(text)
        if isinstance(data, dict) and ("products" in data or "items" in data):
            data = data.get("products", data.get("items"))
        rows = many(data)
    if not rows or len(rows) > MAX_ROWS or not all(isinstance(r, dict) and r for r in rows):
        raise ValueError("Use 1 to 25,000 nonempty product objects.")
    return rows


def feed_rows(path):
    return decode_rows(local(path), Path(path).suffix.lower())


def page_data(source):
    """Return candidate rows, document text, warnings, and origin type."""
    if "://" in source:
        if not source.startswith("https://"):
            raise ValueError("Use HTTPS for public product pages.")
        text, _ = fetch(source)
    else:
        text = local(source)
    if not text.strip():
        raise ValueError("Empty product input.")
    if text.lstrip().startswith(("{", "[")):
        data = json.loads(text)
        rows = products(data)
        if not rows and isinstance(data, dict) and ("@graph" in data or "@type" in data):
            raise ValueError("No Product or sellable variant in the supplied JSON-LD.")
        records = rows or decode_rows(text)
        if not any(any(k in record for k in ("name","title","sku","item_id","gtin","description","offers","price")) for record in records):
            raise ValueError("Could not identify a product in this JSON input.")
        return records, "", [], "JSON-LD" if rows else "Product record"
    if not re.search(r"<[A-Za-z!][^>]*>", text):
        return [{"name": text.strip().splitlines()[0][:160]}], text, [
            "Using plain text. No page markup was tested."], "Product notes"
    p = Page()
    p.feed(text)
    p.close()
    rows = products(p.scripts)
    source_label = "JSON-LD" if rows else "Page metadata"
    copy = " ".join(p.main or p.copy)
    if not rows:
        name = p.meta.get("og:title") or " ".join(p.headings)
        if not name or re.search(r"(captcha|access denied|just a moment|verify you are|robot check|page not found)", name, re.I):
            raise ValueError("No usable product found. Save the rendered page or supply JSON.")
        rows = [{"name": name, "description": p.meta.get("og:description"),
                 "image": p.meta.get("og:image"), "url": p.meta.get("og:url"),
                 "price": p.meta.get("product:price:amount"),
                 "priceCurrency": p.meta.get("product:price:currency"),
                 "availability": p.meta.get("product:availability")}]
        p.warnings.append("No Product JSON-LD found. Check this is a product page. Using page metadata.")
    return rows, copy, p.warnings, source_label


ID_KEYS = ("item_id", "sku", "id", "gtin", "gtin8", "gtin12", "gtin13", "gtin14", "asin", "ASIN", "mpn")


def ids(row):
    return {str(row[k]).strip() for k in ID_KEYS if row.get(k) and isinstance(row[k], (str, int))}


def select(rows, sku=None, match=None):
    if sku:
        rows = [r for r in rows if sku in ids(r)]
    elif match is not None:
        same = [r for r in rows if ids(r) & ids(match)]
        if len(same) == 1:
            return same[0]
        if not same:
            raise ValueError("No matching ID. Use an explicit platform ID after verifying the same variant.")
        rows = same
    if len(rows) != 1:
        hint = ", ".join("/".join(sorted(ids(r))) or "(no ID)" for r in rows[:6])
        raise ValueError(f"Expected one matching product, got {len(rows)}. Select a unique SKU or GTIN. {hint}")
    return rows[0]
