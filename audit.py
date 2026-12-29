#!/usr/bin/env python3
"""Agentic Commerce Audit, a zero-dependency product evidence checker."""
import argparse
import csv
import http.client
import sys
from pathlib import Path

from product_audit.checks import ROUTES
from product_audit.engine import audit
from product_audit.reports import render


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("product", nargs="?", help="HTTPS URL or local HTML, JSON-LD, JSON or text file")
    parser.add_argument("--demo", action="store_true", help="Run the offline headphones example")
    parser.add_argument("--sku", help="Select a unique item identifier on a multi-product page")
    parser.add_argument("--offer", help="Select one offer by @id, SKU, offer_id or URL")
    for key, route in ROUTES.items():
        parser.add_argument("--" + key, metavar="FILE", help=route["label"] + " · JSON, JSONL, TSV or CSV")
        parser.add_argument("--" + key + "-id", metavar="ID", help="Explicitly link this channel ID to the input product")
    parser.add_argument("--budget", help='Strict price limit with currency, such as "200 USD"')
    parser.add_argument("--clearance", help='Maximum open height, such as "15 in"')
    parser.add_argument("--questions", help="Additional JSON test definitions")
    parser.add_argument("--format", choices=["md", "html", "json"], help="Default is Markdown or inferred from output suffix")
    parser.add_argument("-o", "--output", help="Write a local report. Existing reports require --replace.")
    parser.add_argument("--replace", action="store_true", help="Overwrite the selected report file")
    args = parser.parse_args(argv)
    feeds = {key: getattr(args, key) for key in ROUTES}
    linked = {key: getattr(args, key + "_id") for key in ROUTES}
    if args.demo:
        if args.product or any(feeds.values()) or any(linked.values()):
            parser.error("The demo cannot be mixed with your product or feeds.")
        base = Path(__file__).resolve().parent / "examples"
        args.product = str(base / "headphones.html")
        args.budget = args.budget or "150 USD"
        feeds = {"openai": base / "openai.jsonl", "google": base / "google.json", "muse": base / "muse.csv"}
    if not args.product:
        parser.error("Supply a product URL, file path, or --demo.")
    fmt = args.format or {".html": "html", ".json": "json"}.get(Path(args.output or "").suffix.lower(), "md")
    try:
        data = audit(args.product, sku=args.sku, offer=args.offer, feeds=feeds, linked=linked,
                     budget=args.budget, clearance=args.clearance, tests=args.questions)
        result = render(data, fmt)
        if args.output:
            target = Path(args.output)
            for path in [args.product, args.questions, *feeds.values()]:
                if path and "://" not in str(path) and target.resolve() == Path(path).resolve():
                    parser.error("Choose a report path different from every input.")
            with target.open("w" if args.replace else "x", encoding="utf8") as stream:
                stream.write(result)
            print(f"Saved {target}", file=sys.stderr)
        else:
            sys.stdout.write(result)
    except (OSError, http.client.HTTPException, ValueError, csv.Error, RecursionError) as exc:
        parser.exit(2, f"Audit stopped — {exc}\n")


if __name__ == "__main__":
    main()
