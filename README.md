# Agentic Commerce Audit

**Everyone says “clean your product data.” Which questions can it actually answer?**

This open-source audit traces a buying decision across a product page, structured data and the catalog records a merchant supplies. It covers four discovery paths — ChatGPT, Google AI Mode, Meta Muse and Instinct.

[Read a sample audit](examples/report.md) · [Use with an AI assistant](SKILL.md) · [Run the research experiment](research/README.md) · [Download ZIP](https://github.com/bibekairo/agentic-commerce-audit/archive/refs/heads/main.zip)

## One product, two very different answers

A shopper wants headphones under $150 with a microphone that works over a cable. The page says **built-in mic**, **Bluetooth** and **3.5 mm cable**. The FAQ adds one crucial detail. The microphone works only over Bluetooth.

| Evidence in the fictional demo | Under $150? | Wired microphone? |
| --- | --- | --- |
| Page text | Yes · $149 | No · FAQ rules it out |
| Page JSON-LD | Yes · $149 | Unknown |
| OpenAI feed export | Yes · $149 | Unknown |
| Google Merchant Center export | Yes · $149 | No · product Q&A |
| Connected catalog export | No · $159 | Unknown |
| Amazon listing for Instinct's US path | Unchecked | Unchecked |

**What the merchant can fix** — Confirm which price applies to the navy model, then put the microphone limitation in the descriptions that currently omit it. If the shopper requires a wired mic, excluding this item is the right outcome.

These are input snapshots. No assistant was queried for this demo. Discovery, indexing, eligibility and recommendation are separate questions.

**[Field test — a half inch changes the answer](research/README.md#a-half-inch-changes-the-answer)** · A real shopper wanted to know whether a coffee maker would fit under a cabinet. Four extracts from three sites yielded three distinct answers for the same clearance.

## Use it in a chat

1. Open [SKILL.md](SKILL.md) and download or copy it into a chat that can work with files or web pages.
2. Share a public product URL, saved product page or product facts. Include the variant and country. Add only redacted feed records you are comfortable sharing with that provider.
3. Use a question a buyer would actually ask.

> Use the attached audit guide on this URL. I’m buying the navy model in the US. I need calls over a 3.5 mm cable, and my limit is $150. Show me what each source proves, where they conflict and what to fix. Leave unavailable feeds unchecked.

The guide works on its own. Results from manual AI review may vary. Use the Python checker for consistent, testable comparisons. It runs locally with Python 3.10+ and the standard library. No package installation, account or API key is needed.

## Run the checker

From the extracted project folder, try the built-in demo. Open `report.html` in your browser to see the evidence by source.

```sh
python3 audit.py --demo -o report.html
```

On Windows, use `py -3` in place of `python3`. With no output file the command prints Markdown. The file extension selects HTML, JSON or Markdown. Existing files are protected unless you pass `--replace`.

### Audit a public URL or a saved product

```sh
python3 audit.py "https://your-store.example/products/navy-headphones" --budget "150 USD"
python3 audit.py examples/coffee.json --clearance "15 in" -o coffee.html
```

Replace the .example URL with your product page. The URL reader makes an HTTPS request for the public HTML. It runs no JavaScript and sends no store login. If blocked, use saved rendered HTML, a single product JSON record, JSON-LD, or a text file. Treat plain text as notes. Check what the reader extracted before relying on it.

### Compare an exact variant with four records

```sh
python3 audit.py examples/headphones.html --sku S40-NV \
  --openai examples/openai.jsonl --google examples/google.json \
  --muse examples/muse.csv --instinct examples/instinct.json \
  --instinct-id B000DEMO01 --budget "150 USD" \
  --questions examples/questions.json -o comparison.json
```

Omit any channel for which you lack data. With only a page, you get a preview of potential field mappings and an explicit list of unchecked sources. A row supplied by you is evidence of what you exported. It cannot prove a platform accepted or used it.

| Input | What gets checked |
| --- | --- |
| Page | Static HTML text, Product JSON-LD, ProductGroup variants, linked @graph offers, selected metadata and fallback headings |
| `--openai` | Selected stable discovery fields, variant options, flag precedence, returns, stock, dimensions, prices and unsupported FAQ lists |
| `--google` | Core Merchant Center fields, FAQ pairs, structured titles, stock vocabulary and preorder dates |
| `--muse` | A normalized connected-catalog export. Checks mapped content, variant, price and stock using partner guidance |
| `--instinct` | A normalized Amazon listing for the US Alexa for Shopping integration. Tests listing evidence and ASIN format. Other Instinct paths remain unobserved |

**Matching.** Use the same market, seller and snapshot time across inputs. The checker looks for a unique shared item identifier, such as an SKU or GTIN. It rejects ambiguous matches. To link a different ID after manual verification use `--openai-id`, `--google-id`, `--muse-id` or `--instinct-id`. For multiple page offers use `--offer` and the exact offer URL, ID or SKU. Shared page text is withheld on multi-product inputs to reduce evidence leaking between variants. Never rely on an ID alone to prove a match.

**Formats.** Use UTF-8 CSV, TSV, JSON objects, arrays or JSONL for exports. Keep identifiers as strings, select a subset below 6 MiB and 25,000 rows, and encode nested CSV cells as JSON. [Example files](examples/) show the field names. The Muse and Instinct formats are local conventions rather than vendor API schemas.

**Add your own questions.** See [questions.json](examples/questions.json). A prompt is a display label. The field, operator and expected value define the check. Use `show`, `eq`, `gt`, `gte`, `lt` or `lte`. Fields include `stock`, `price`, `shipping`, `returns`, `return_days`, `size`, `color`, `material`, `height`, `width`, `length`, `depth`, `open_height` and `wired_mic`. A simple additionalProperty named Care becomes `spec.care`. Measurements are normalized to millimeters. Money checks require an explicit currency. The budget is a strict upper bound on item price before tax and shipping.

## What the results mean

- **Meets / Fails** compare a stated fact with a constraint. A failed match can prevent a bad purchase.
- **Found / Unknown** distinguish located evidence from a question that remains open.
- **Conflict** calls out different comparable values. Check the underlying facts before editing anything.
- **Unchecked** means the actual source was unavailable. The report never invents a private feed or ranking score.

The Python reader uses a small set of English patterns for wired microphone support, open height and clearly labeled price and stock lines. Unrecognized wording, prices shown only in images, dynamic options, multiple documents and shipping zones often need manual review. Check the evidence sections for false matches. This is a focused audit, not an exhaustive feed validator. It cannot determine live checkout totals, a hidden ranking formula or why an agent skipped a product.

## Research and testing

[Study design, field sources and limitations](research/README.md) · [Dated platform references](product_audit/routes.json) · [Test cases](tests/test_audit.py)

```sh
python3 -m unittest discover -s tests -v
python3 research/study.py prepare private/first-study
```

The second command prepares 12 shuffled prompts. It compares missing information, prose and structured attributes. Record actual replies separately before scoring. The study sends no requests to AI services.

## Privacy and contributions

Local file audits work offline. URL mode contacts the requested host and any permitted redirects. Use public URLs you have permission to inspect. The HTML report has no tracking or external assets. Reports may include product details. Keep sensitive inputs and outputs in `private/` or `reports/` and inspect files before sharing.

To contribute, open an issue or pull request with a public source, a small fictional example and the result you expected. Keep undocumented platform behavior labeled as a hypothesis.

[MIT license](LICENSE) · Independent project by [bibekairo](https://github.com/bibekairo). No platform affiliation.
