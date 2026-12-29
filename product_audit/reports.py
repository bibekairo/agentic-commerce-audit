"""Offline report renderers. Merchant inputs are untrusted text."""
import html
import json
import re
from pathlib import Path

NOTICE = ("This audit checks the supplied evidence. It cannot see a private index, confirm ingestion "
          "or predict which product an agent will recommend.")
KEY = "Unknown means no usable evidence in this input. Fails means the observed value misses the request."


def label(field):
    return field.replace("_", " ").replace("spec.", "").capitalize()


def evidence(src):
    for field, items in sorted(src["facts"].items()):
        for item in items:
            val, path = item["value"], item["path"]
            excerpt = item.get("evidence")
            yield label(field), val, path, excerpt if excerpt and val != excerpt else ""


def notes(report, key):
    route = report["routes"][key]
    if not route["checked"]:
        found = ", ".join(route["candidate_fields"]) or "none"
        absent = ", ".join(route["unverified_fields"]) or "none in this subset"
        return [f"Unchecked. Supply the matching record for {route['label']}.",
                f"Possible page mappings — {found}.",
                f"Still unverified on the page — {absent}."]
    return report["sources"][key]["issues"] or [
        "No flags from the selected checks. Platform approval and ranking remain unknown."]


def md(s):
    text = html.escape(str(s), quote=False)
    return re.sub(r"([\\|\x60*_\[\]~!])", r"\\\1", " ".join(text.split()))


def answer(a):
    return a["state"] + (" · " + a["value"] if a["value"] else "")


def conflict(c, r):
    return " · ".join(r["sources"][key]["label"] + " " + ", ".join(values)
                      for key, values in c["values"].items())


def markdown(r):
    out = ["# " + md(r["title"]), "", "**Agentic Commerce Audit** · " +
           md(" / ".join(r["identifiers"]) or "No item ID supplied"), "", NOTICE, ""]
    if r["warnings"]:
        out += ["> " + md(a) for a in r["warnings"]] + [""]
    out += ["## Shopper questions", "", "| Question | " +
            " | ".join(md(s["label"]) for s in r["sources"].values()) + " |",
            "|" + " --- |" * (len(r["sources"]) + 1)]
    for q in r["questions"]:
        out.append("| " + md(q["prompt"]) + " | " +
                   " | ".join(md(answer(v)) for v in q["answers"].values()) + " |")
    out += ["", KEY, "", "## Where sources disagree", ""]
    for c in r["conflicts"]:
        out.append("- **" + md(label(c["field"])) + "** — " + md(conflict(c, r)))
    if not r["conflicts"]:
        out.append("No disagreement detected among comparable values.")
    out += ["", "## What to check next", ""]
    out += ["- " + md(a) for a in r["actions"] + r["sources"]["page"]["issues"]] or ["Verify live offers."]
    out += ["", "## Four discovery paths"]
    for key, route in r["routes"].items():
        state = "supplied" if route["checked"] else "unchecked"
        out += ["", f"### {route['name']} · {state}", "", route["scope"], ""]
        out += ["- " + md(x) for x in notes(r, key)]
        out += ["", route["action"], "", " · ".join(f"[{name}]({link})" for name, link in route["sources"]),
                "", "Reviewed " + route["reviewed"]]
    out += ["", "## Evidence", ""]
    for src in r["sources"].values():
        out += ["### " + md(src["label"]), "", "| Fact | Value | Location | Original evidence |",
                "| --- | --- | --- | --- |"]
        out += ["| " + " | ".join(md(v) for v in line) + " |" for line in evidence(src)]
        out += [""]
    return "\n".join(out)


def webpage(r):
    def e(x):
        return html.escape(str(x))

    css = Path(__file__).with_name("report.css").read_text(encoding="utf8")

    def listing(items):
        return "<ul>" + "".join(f"<li>{e(i)}</li>" for i in items) + "</ul>"

    def table(head, rows):
        return ('<div class="scroll"><table><thead><tr>' +
                "".join(f'<th scope="col">{e(k)}</th>' for k in head) +
                "</tr></thead><tbody>" + "".join(
                    '<tr><th scope="row">' + row[0] + "</th>" +
                    "".join(f"<td>{s}</td>" for s in row[1:]) + "</tr>" for row in rows)
                + "</tbody></table></div>")

    def result(a):
        state, value = e(a["state"]), e(a["value"])
        return f'<span class="state {state}">{state}</span>' + (f"<small>{value}</small>" if value else "")

    out = ['<!doctype html><html lang="en"><head><meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width,initial-scale=1">',
           '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">',
           f'<title>{e(r["title"])} | Agentic Commerce Audit</title><style>{css}</style></head><body><main>',
           '<header><div class="brand"><i></i> Agentic Commerce Audit</div><span>RESEARCH EDITION &nbsp; / &nbsp; 1.0</span></header>',
           '<section class="lead"><div class="kicker">PRODUCT EVIDENCE</div>',
           f'<h1>{e(r["title"])}</h1><code>{e(" / ".join(r["identifiers"]) or "No item ID supplied")}</code>',
           f'<p>{NOTICE}</p></section><div class="metrics">']
    for n, desc in [(len(r["questions"]), "Shopper questions"), (len(r["sources"]), "Inputs checked"),
                    (len(r["conflicts"]), "Conflicting facts"),
                    (sum(not x["checked"] for x in r["routes"].values()), "Unchecked routes")]:
        out.append(f"<div><b>{n:02d}</b>{desc}</div>")
    out += ["</div>"]
    if r["warnings"]:
        out.append('<aside>' + listing(r["warnings"]) + "</aside>")
    out += ["<h2>What can a shopper find out?</h2>", f"<p>{KEY}</p>",
            table(["Shopper question"] + [v["label"] for v in r["sources"].values()],
                  [[e(q["prompt"])] + [result(a) for a in q["answers"].values()] for q in r["questions"]])]
    if r["conflicts"]:
        out.append("<h2>Where sources disagree</h2>")
        for c in r["conflicts"]:
            out.append("<aside><strong>" + e(label(c["field"])) + "</strong> &nbsp; " + e(conflict(c, r)) + "</aside>")
    out += ["<h2>What to check next</h2>",
            listing(r["actions"] + r["sources"]["page"]["issues"] or ["Verify the current offer before purchase."]),
            '<h2>Four discovery paths</h2><div class="cards">']
    for key, route in r["routes"].items():
        state = "SUPPLIED" if route["checked"] else "UNCHECKED"
        links = " · ".join(f'<a href="{e(link)}" rel="noreferrer">{e(name)}</a>' for name, link in route["sources"])
        out += [f'<article><div class="kicker">{state} &nbsp; / &nbsp; {e(route["reviewed"])}</div>',
                f'<h3>{e(route["name"])}</h3><p>{e(route["scope"])}</p>', listing(notes(r, key)),
                f'<p>{e(route["action"])}</p><div class="links">{links}</div></article>']
    out += ["</div><h2>Inspect the evidence</h2>"]
    for src in r["sources"].values():
        out += ["<details><summary>" + e(src["label"]) + "</summary>",
                table(["Fact", "Value", "Location", "Original evidence"],
                      [[e(v) for v in line] for line in evidence(src)]), "</details>"]
    out += ['<footer>Generated locally · No tracking · <a rel="noreferrer" href="https://github.com/bibekairo/agentic-commerce-audit">Source and methodology</a></footer>',
            "</main></body></html>"]
    return "\n".join(out)


def render(r, fmt):
    if fmt == "json":
        return json.dumps(r, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    return webpage(r) if fmt == "html" else markdown(r)
