import csv
import io
import json
import subprocess
import sys
import tempfile
import unittest
from http.client import HTTPMessage
from pathlib import Path
from unittest.mock import patch

from product_audit.checks import gtin_ok
from product_audit.engine import audit, outcome, question, source
from product_audit.facts import unique
from product_audit.inputs import (MAX_BYTES, decode_rows, destination, fetch, products,
                                  read_bounded, select)
from product_audit.reports import render
from research.study import prepare, score, trials

BASE = Path(__file__).resolve().parents[1]
EX = BASE / "examples"
PAGE = EX / "headphones.html"
OAI = EX / "openai.jsonl"


def facts(data, key="page"):
    return source(data, key, key)["facts"]


def values(data, field, key="page"):
    return unique(facts(data, key), field)


def flag(data, key="openai"):
    return "\n".join(source(data, key, key)["issues"])


class Temp(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = Path(d.name)

    def write(self, path, val):
        p = self.d / path
        p.write_text(val if isinstance(val, str) else json.dumps(val), encoding="utf8")
        return p


class Cases(Temp):
    def test_headphone_tradeoff(self):
        report = audit(PAGE, feeds={"openai": OAI, "google": EX / "google.json",
                                    "muse": EX / "muse.csv"}, budget="150 USD")
        by = {q["field"]: q["answers"] for q in report["questions"]}
        self.assertEqual(by["wired_mic"]["page"]["state"], "Unknown")
        self.assertEqual(by["wired_mic"]["openai"]["state"], "Unknown")
        self.assertEqual(by["wired_mic"]["copy"]["state"], "Fails")
        self.assertEqual(by["wired_mic"]["google"]["state"], "Fails")
        self.assertEqual(by["price"]["muse"]["state"], "Fails")
        self.assertEqual([c["field"] for c in report["conflicts"]], ["price"])
        self.assertFalse(report["routes"]["instinct"]["checked"])
        self.assertIn("ASIN", render(report, "md"))

    def test_clearance(self):
        low = audit(EX / "coffee.json", clearance="15 in")
        high = audit(EX / "coffee.json", clearance="42 cm")
        self.assertEqual(low["questions"][0]["answers"]["page"], {"value": "419.1 mm", "state": "Fails"})
        self.assertEqual(high["questions"][0]["answers"]["page"]["state"], "Meets")

    def test_closed_alone_is_unknown(self):
        q = question("open_height", "Opens?", "lte", "15 in")
        self.assertEqual(outcome(q, facts({"height": "13 in"}))["state"], "Unknown")

    def test_positive_and_negative_examples(self):
        for text in ("Open height: 16.5 inches", "Height with lid open: 16.5 in", "16.5 in tall with handle open"):
            self.assertEqual(values({"description": text}, "open_height"), ["419.1 mm"])
        self.assertEqual(values({"description": "The mic works in wired mode."}, "wired_mic"), ["yes"])
        self.assertEqual(values({"description": "Does the mic work in wired mode?"}, "wired_mic"), [])
        self.assertEqual(values({"description": "Whether the mic works in wired mode is unclear."}, "wired_mic"), [])
        self.assertEqual(values({"description": "3.5 mm wired playback and mic for calls."}, "wired_mic"), [])

    def test_intrinsic_conflict(self):
        d = facts({"description": "Wired mic: yes. Wired mic: no."})
        self.assertEqual(outcome(question("wired_mic", "Mic?", "eq", "yes"), d)["state"], "Conflict")

    def test_alternate_measurement_typography(self):
        for text in ('13.1""H closed (16.5""H when open)', "Height (with lid open): 41.91 cm",
                     'The height with handle open is 16.5".'):
            self.assertEqual(values({"description":text}, "open_height"), ["419.1 mm"])

    def test_ambiguous_clearance(self):
        for text in ("Open height: 12 in – 17 in.", "About 12 inches with handle open",
                     "Height with lid open: 13 in?", "12 to 17 in with lid open"):
            self.assertEqual(values({"description":text}, "open_height"), [])

    def test_conditional_mic_support(self):
        for text in ("The mic works when wired only if you buy an adapter.",
                     "The mic works when wired with an optional accessory.",
                     "The mic works in wired mode, provided you use a special cable."):
            self.assertEqual(values({"description":text}, "wired_mic"), [])

    def test_currency_boundaries(self):
        q = question("price", "Budget", "lt", "150 USD")
        self.assertEqual(outcome(q, facts({"price": "150 USD"}))["state"], "Fails")
        self.assertEqual(outcome(q, facts({"price": "150 CAD"}))["state"], "Unknown")
        self.assertEqual(outcome(q, facts({"price": "120"}))["state"], "Unknown")

    def test_scope(self):
        report = audit(PAGE)
        self.assertFalse(any(x["checked"] for x in report["routes"].values()))
        self.assertIn("image_link", report["routes"]["google"]["candidate_fields"])
        self.assertIn("target_countries", report["routes"]["openai"]["unverified_fields"])

    def test_explicit_link_only(self):
        feeds = {"instinct": EX / "instinct.json"}
        with self.assertRaisesRegex(ValueError, "No matching ID"):
            audit(PAGE, feeds=feeds)
        r = audit(PAGE, feeds=feeds, linked={"instinct": "B000DEMO01"})
        self.assertTrue(r["warnings"])
        self.assertEqual(r["questions"][0]["answers"]["instinct"]["state"], "Fails")

    def test_qa_scope(self):
        item = {"question_and_answer": {"question": "Mic?", "answer": "Wired mic: no"}}
        self.assertEqual(values(item, "wired_mic", "openai"), [])
        self.assertEqual(values(item, "wired_mic", "google"), ["no"])
        self.assertIn("Raw FAQs", flag(item))
        self.assertEqual(values({"faq": "Wired mic: yes"}, "wired_mic", "google"), [])
        self.assertIn("both question", flag({"question_and_answer": {"answer": "Only"}}, "google"))

    def test_query_on_custom_property(self):
        record = self.write("x.json", {"name":"Mug", "additionalProperty":[{"name":"Care", "value":"Hand wash"}]})
        q = self.write("queries.json",[{"prompt":"Machine safe?", "field":"spec.care", "op":"eq", "value":"Dishwasher"}])
        self.assertEqual(audit(record, tests=q)["questions"][0]["answers"]["page"]["state"], "Fails")

    def test_question_validation(self):
        with self.assertRaises(ValueError):
            question("height", "Height", "lt", "2")
        with self.assertRaises(ValueError):
            question("price", "Price", "eq", "5")
        with self.assertRaises(ValueError):
            question("color", "Color", "gte", "green")

    def test_missing_visible_data(self):
        p = self.write("p.html", "<h1>Headset</h1><main>Wired <b>mic</b>: no</main>")
        r = audit(p)
        self.assertTrue(r["warnings"])
        self.assertEqual(r["questions"][0]["answers"]["copy"]["state"], "Fails")

    def test_metadata(self):
        path = self.write("meta.html", '<meta property="og:title" content="Chair"><meta property="product:price:amount" content="42"><meta property="product:price:currency" content="USD">')
        self.assertEqual(unique(audit(path)["sources"]["page"]["facts"], "price"), ["42 USD"])

    def test_malformed_jsonld(self):
        p = self.write("bad.html", '<script type="application/ld+json">{bad}</script><h1>Example</h1>')
        self.assertIn("JSON-LD block", audit(p)["warnings"][0])

    def test_no_product(self):
        for name, data in [("blank.txt"," "), ("no.html","<h1>Access denied</h1>"), ("no.json",{"@type":"Person"})]:
            with self.assertRaises(ValueError):
                audit(self.write(name, data))

    def test_conflicting_variants(self):
        variants = [{"@type":"Product", "sku":k, "name":"Headphones"} for k in ("A","B")]
        p = self.write("variants.html", '<script type="application/ld+json">' +
                       json.dumps(variants) + "</script><p>Wired mic: yes</p>")
        with self.assertRaisesRegex(ValueError, "Select"):
            audit(p)
        self.assertNotIn("copy", audit(p, sku="B")["sources"])

    def test_report_escaping(self):
        title = "<script>alert(1)</script>|[click](bad)"
        r = audit(self.write("unsafe.json", {"name":title}))
        self.assertNotIn("<script>", render(r, "html"))
        self.assertNotIn("[click]", render(r, "md"))
        self.assertEqual(json.loads(render(r, "json"))["title"], title)

    def test_cli(self):
        path = self.d / "report.html"
        cmd = [sys.executable, str(BASE/"audit.py"), "--demo", "-o", str(path)]
        subprocess.run(cmd, cwd=self.d, check=True, capture_output=True)
        self.assertIn("Where sources disagree", path.read_text())
        self.assertEqual(subprocess.run(cmd, cwd=self.d, capture_output=True).returncode, 2)


class Rules(unittest.TestCase):
    def test_variant_flag(self):
        self.assertIn("ignores", flag({"variant_dict":{"color":"red"}}))
        item = {"item_id":"X", "group_id":"G", "listing_has_variations":True, "variant_dict":'{"size":"6"}'}
        self.assertEqual(values(item, "size", "openai"), ["6"])
        self.assertIn("Conflicting size", flag({**item, "size":"8"}))

    def test_offer_separation(self):
        item = {"offers":[{"price":"23 USD","sku":"A"}, {"price":"54 USD","sku":"B"}]}
        self.assertEqual(values(item, "price"), [])
        self.assertEqual(unique(source(item, "page", "", offer_id="B")["facts"], "price"), ["54 USD"])
        self.assertEqual(values({"offers":{"@type":"AggregateOffer","lowPrice":"1 USD"}}, "price"), [])

    def test_graph_links_and_groups(self):
        data = {"@graph":[{"@type":"ProductGroup","brand":"Example","hasVariant":[{"@id":"#x"}]},
                          {"@id":"#x","@type":"Product","sku":"A","offers":{"@id":"#offer"}},
                          {"@id":"#offer","price":"28.00 USD","@type":"Offer"}]}
        rows = products(data)
        self.assertEqual(len(rows), 1)
        self.assertEqual(values(rows[0], "brand"), ["Example"])
        self.assertEqual(values(rows[0], "price"), ["28 USD"])

    def test_dedicated_feed_types(self):
        rows = decode_rows('id,title\n0001,"Fit, blue"\n', ".csv")
        self.assertEqual(rows[0], {"id":"0001","title":"Fit, blue"})
        self.assertEqual(decode_rows("id\ttitle\nA\tABC\n", ".tsv")[0]["title"], "ABC")
        self.assertRaises(ValueError, decode_rows, "id,id\n1,2\n", ".csv")
        self.assertRaises(ValueError, decode_rows, "id,title\n1\n", ".csv")
        self.assertRaises(ValueError, select, [rows[0],rows[0]], "0001")

    def test_legacy_search_override(self):
        issues = flag({"enable_search":False, "is_eligible_search":True,
                       "is_eligible_checkout":True, "is_ads_eligible":True})
        self.assertIn("takes precedence", issues)
        self.assertIn("Search is disabled", issues)

    def test_gtin(self):
        self.assertTrue(gtin_ok("09506000134352"))
        self.assertFalse(gtin_ok("09506000134353"))
        self.assertFalse(gtin_ok("00000000"))

    def test_omit_shipping(self):
        self.assertEqual(values({"price":"5 USD"}, "shipping", "openai"), [])
        self.assertEqual(values({"shipping_price":"0.00 USD"}, "shipping", "openai"), ["0 USD"])

    def test_return_policy(self):
        item = {"return_policy":"https://shop.example/policy", "return_deadline_in_days":30}
        self.assertEqual(values(item, "returns", "openai"), [])
        self.assertEqual(values(item, "return_days", "openai"), [])
        self.assertIn("policy URL", flag(item))
        self.assertEqual(values({**item,"accepts_returns":False}, "returns", "openai"), ["no"])

    def test_google_specific(self):
        self.assertIn("availability_date", flag({"availability":"preorder"}, "google"))
        self.assertIn("uses title", flag({"title":"A","structured_title":{"content":"B"}}, "google"))
        self.assertIn("preorder", flag({"availability":"pre_order"}, "google"))
        self.assertIn("Invalid availability", flag({"availability":"preorder"}))

    def test_google_sale_ambiguity(self):
        self.assertEqual(values({"price":"25 USD","sale_price":"15 USD",
                                 "sale_price_effective_date":"a/b"}, "price", "google"), [])

    def test_sale_inputs(self):
        self.assertEqual(values({"price":"25 USD", "sale_price":"15 USD"}, "price", "openai"), ["15 USD"])
        self.assertEqual(values({"price":"25 USD", "sale_price":"50 USD"}, "price", "openai"), ["25 USD"])
        self.assertIn("schedule", flag({"availability_date":"2027-01-01"}))

    def test_dimensions_override(self):
        item = {"height":"10", "dimensions_unit":"in","dimensions":{"height":"25","width":"40","unit":"cm"}}
        self.assertIn("overrides", flag(item))
        self.assertEqual(values(item,"height","openai"), ["250 mm"])

    def test_unknown_stock(self):
        self.assertIn("explicitly unknown", flag({"availability":"unknown"}))
        self.assertEqual(values({"availability":"unknown"}, "stock"), [])


class Network(unittest.TestCase):
    def test_limits(self):
        self.assertRaises(ValueError, read_bounded, io.BytesIO(b"x" * (MAX_BYTES+1)))

    def test_destinations(self):
        for url in ["https://127.0.0.1/", "https://[::1]/", "https://169.254.169.254/",
                    "https://192.168.0.1/", "http://example.org", "https://user@example.org",
                    "https://example.org:9443/"]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                destination(url)

    @patch("product_audit.inputs.socket.getaddrinfo")
    def test_mixed_answers(self, resolve):
        resolve.return_value = [(2, 1, 6, "", (ip, 443)) for ip in ["1.1.1.1", "10.1.2.3"]]
        self.assertRaises(ValueError, destination, "https://shop.example/x")

    @patch("product_audit.inputs.ssl.create_default_context")
    @patch("product_audit.inputs.socket.socket")
    @patch("product_audit.inputs.socket.getaddrinfo")
    @patch("product_audit.inputs.http.client.HTTPSConnection")
    def test_redirect_rechecked(self, https, dns, sock, tls):
        dns.side_effect = [[(2, 1, 6, "", (ip, 443))] for ip in ("1.1.1.1", "127.0.0.1")]
        resp = https.return_value.getresponse.return_value.__enter__.return_value
        resp.status = 302
        resp.getheader.return_value = "https://other.example/"
        self.assertRaises(ValueError, fetch, "https://shop.example/x")
        self.assertEqual(https.call_count, 1)
        sock.return_value.__enter__.return_value.connect.assert_called_once_with(("1.1.1.1",443))

    @patch("product_audit.inputs.ssl.create_default_context")
    @patch("product_audit.inputs.socket.socket")
    @patch("product_audit.inputs.socket.getaddrinfo")
    @patch("product_audit.inputs.http.client.HTTPSConnection")
    def test_fetch_into_audit(self, https, dns, sock, tls):
        dns.return_value = [(2, 1, 6, "", ("1.1.1.1", 443))]
        resp = https.return_value.getresponse.return_value.__enter__.return_value
        resp.status, resp.headers = 200, HTTPMessage()
        resp.headers["Content-Type"] = "text/html;charset=utf-8"
        resp.read.return_value = PAGE.read_bytes()
        self.assertEqual(audit("https://shop.example/x")["identifiers"], ["S40-NV"])
        self.assertEqual(tls.return_value.wrap_socket.call_args.kwargs["server_hostname"], "shop.example")


class Experiment(Temp):
    def test_design(self):
        self.assertEqual(len(trials(23)), 12)
        self.assertEqual(trials(23), trials(23))
        self.assertNotEqual(trials(23), trials(17))

    def test_no_claim_without_data(self):
        location = self.d / "study"
        prepare(location, 17)
        self.assertRaises(ValueError, score, location)
        self.assertRaises(FileExistsError, prepare, location, 1)

    def test_scoring_and_duplicates(self):
        location = self.d / "study"
        prepare(location, 17)
        key = trials(17)
        with (location / "answers.csv").open("a", newline="") as f:
            for trial, val in key.items():
                csv.writer(f).writerow([trial, "Fixture", 1, val["expected"], ""])
        self.assertEqual(sum(r["correct"] for r in score(location)), 12)
        with (location / "answers.csv").open("a", newline="") as f:
            csv.writer(f).writerow(["T01", "Fixture", 1, "no", ""])
        self.assertRaises(ValueError, score, location)
