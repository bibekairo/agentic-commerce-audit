# Which fact changed the decision?

A correct recommendation needs evidence for the shopper's actual constraint. This project separates three questions.

| Question | Evidence |
| --- | --- |
| Does a field have a supported format? | A dated specification and the actual row |
| Can a reader answer a buying question? | The relevant fact, seller, variant, units and threshold |
| Did a service use that evidence? | A recorded service response, with its limitations |

A field can pass the first test and fail the second. The first two alone cannot establish the third.

## A real measurement

[Keurig's K-Elite specifications](https://mgmt-prod-gcp.keurig.com/p/K-Elite-Single-Serve-Coffee-Maker) list the brewer as 13.1 inches high. A separate measurement gives 16.5 inches with the handle open. The gap is 3.4 inches. With only the first measurement, the honest answer to the 15-inch question is **unknown**. With the second, the answer is **no**.

[The local extract](../examples/coffee.json) is a hand-built record using the manufacturer's measurements checked on December 29, 2026. It is not a copy of Keurig's actual JSON-LD or private feed. Use it for reasoning about clearance only. It omits price, images, stock and other unrelated information.

```sh
python3 audit.py examples/coffee.json --clearance "15 in"
python3 audit.py examples/coffee.json --clearance "18 in"
```

Expected values are 419.1 mm for the open brewer, 381 mm for the first space and 457.2 mm for the second. This checks vertical clearance only. A pass says nothing about room for fingers, rear clearance, or steam.

### A half inch changes the answer

We ran the same numeric check on four short public excerpts, one at a time. Each column asks whether the open height is at most the stated clearance. We used the text of the measurements, without prices or other page content. These are local parser results, not answers from live shopping agents.

| Source excerpt | Open height found | 15 in | 16.25 in | 18 in |
| --- | ---: | --- | --- | --- |
| [Keurig · dimensions table](https://mgmt-prod-gcp.keurig.com/p/K-Elite-Single-Serve-Coffee-Maker) | Unknown | Unknown | Unknown | Unknown |
| [Keurig · expanded specs](https://mgmt-prod-gcp.keurig.com/p/K-Elite-Single-Serve-Coffee-Maker) | 16.5 in | Fails | Fails | Meets |
| [Target · Brushed Slate FAQ](https://www.target.com/p/-/A-53205836) | 16.5 in | Fails | Fails | Meets |
| [Best Buy · older Keurig Care reply for Brushed Gold](https://www.bestbuy.com/site/questions/keurig-k-elite-single-serve-k-cup-pod-coffee-maker-brushed-gold/6326259/question/66f30c98-b911-343d-9af7-423ab6431fdf) | 16 in | Fails | Meets | Meets |

A shopper actually asked the cabinet question on Best Buy. The finishes and publication dates differ, so treating the last two records as interchangeable would be a mistake. The comparison shows why a merchant should verify the exact model and source before answering a borderline case. In development, the Target measurement exposed a parsing failure caused by doubled inch marks. A regression test now covers that formatting.

For a second real-world example, [Sony's WH-1000XM5 guide](https://helpguide.sony.net/mdr/wh1000xm5/v1/en/contents/TP1000534744.html) describes using the **phone's** mic during a call with the supplied cable. Seeing both a microphone and a cable in a specification list cannot settle the question. The Signal 40 demo uses a fictional brand and fabricated listing data to isolate that issue.

## Run a controlled experiment

A narrow hypothesis to test is that a reader gives more evidence-supported answers when the same constraint appears in a structured property than when it appears in prose. A result in either direction is useful.

```sh
python3 research/study.py prepare private/trial-01 --seed 17
```

The script creates 12 shuffled prompts. Two fictional products each have a passing and failing scenario across three versions of the same record. One omits the deciding fact, one includes a sentence, and one supplies a named property. Four questions should be unknown, four yes and four no. Only the researcher sees the answer key.

1. Open `private/trial-01/prompts.md` and send one prompt per fresh session to a model you want to evaluate. Keep web access off if possible. Never send the key or a previous test. Record interface, date, market, personalization and settings in your notes.
2. In `answers.csv` enter the agent name, run number, answer (`yes`, `no` or `unknown`) and a brief note on the supporting evidence. Leave unanswered rows blank. Add another set of rows for each additional agent or run. Use a different shuffled order for repeats and keep each generated key with its own trial folder.
3. Keep refusals, inaccessible services, screenshots and ambiguous answers in separate notes. Report coverage. Score the answer against the evidence the model was given. Inspect the reasoning yourself even when the conclusion is correct.
4. Run the scorer.

```sh
python3 research/study.py score private/trial-01
```

| Output | Meaning |
| --- | --- |
| planned / recorded | Cases in the condition and how many received usable labels |
| correct | Answer agrees with the predetermined key |
| unsupported | Model committed to yes or no despite missing evidence |
| missed | It answered unknown despite sufficient evidence |
| wrong | It gave the opposite of the supported yes/no answer |

A 12-prompt exercise is a pilot. Disclose the sample size, differences in wording and use of browsing. Repeated generations from the same model are correlated. The exercise tests interpretation of supplied facts. It cannot establish whether a production shopping service would retrieve the listing or how a private ranking system works.

## Check real discovery separately

Use one unbranded shopper request, for example asking for headphones under $150 with an analog microphone connection. Freeze time, market and eligibility assumptions where possible. Compare actual offers against independent evidence for the exact variant. Record each mention, false match and correct exclusion. A separate prompt naming a product checks understanding after discovery. Keep those results separate.

For a merchant-approved change, identify a similar unchanged listing as a control. Save before and after data, wait for observable feed or page updates, repeat the same prompts and report failures. Do not attribute a change solely to an edit when inventory, personalization or other conditions changed.

## Rule register

[Machine-readable routes and sources](../product_audit/routes.json) · [Field checks](../product_audit/checks.py) · [Evidence extraction](../product_audit/facts.py)

| Surface | Basis | Scope and open question |
| --- | --- | --- |
| ChatGPT | [Stable upload](https://developers.openai.com/commerce/specs/file-upload/products), [feed delivery](https://developers.openai.com/commerce/guides/submit-product-feeds) | US file upload subset. Public web and retail sources can contribute. A disabled row does not prove the product is absent everywhere. |
| Google AI Mode | [Merchant Center fields](https://support.google.com/merchants/answer/7052112?hl=en), [conversational attributes](https://support.google.com/merchants/answer/17085370), [FAQ](https://support.google.com/merchants/answer/17085211) | Product-level facts, offers and FAQ placement. A supported field is no guarantee of appearance. |
| Meta Muse | [Meta's browser](https://ai.meta.com/muse/shopping/), [Shopify partnership](https://www.shopify.com/enterprise/blog/muse-shop-pay), [commercetools account](https://commercetools.com/blog/meta-muse-for-merchants-questions-answered) | The partner describes an indexed-catalog-first path. This does not establish a fixed ordering for all requests. |
| Instinct | [Amazon partnership](https://www.aboutamazon.com/news/retail/amazon-instinct-alexa-for-shopping) | A US Amazon listing is a proxy for one source. No access to Alexa's candidate set is implied. |

Rules reviewed December 29, 2026. The repo includes no measured live assistant results. It contains source checks, test fixtures and a reproducible study design. If you update a rule, link the primary reference, identify the supported channel, add a failing test and record the review date. Keep partner observations distinct from official requirements.
