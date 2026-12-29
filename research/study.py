"""Offline experiment. Prepare shuffled product cards or score manually recorded answers."""
import argparse
import csv
import json
import random
from collections import Counter, defaultdict
from pathlib import Path

CASES = {
    "coffee": {
        "product": "Countertop coffee maker. Closed height 13 inches.",
        "fact": "Its height with the handle open is 16.5 inches.",
        "structured": {"height_with_handle_open_in": 16.5},
        "tests": [("Can I open it fully under a cabinet with exactly 15 inches of vertical space?", "no"),
                  ("Can I open it fully under a cabinet with exactly 18 inches of vertical space?", "yes")],
    },
    "headset": {
        "product": "Over-ear headset with a built-in microphone, Bluetooth and a 3.5 mm audio cable.",
        "fact": "The built-in microphone works only over Bluetooth.",
        "structured": {"built_in_mic_modes": ["Bluetooth"], "other_mic_modes_supported": False},
        "tests": [("Can I use the built-in microphone over the audio cable alone?", "no"),
                  ("Can I use the built-in microphone over Bluetooth?", "yes")],
    },
}
HEADER = ["trial", "agent", "run", "answer", "notes"]
STATES = ("yes", "no", "unknown")


def trials(seed):
    rows = []
    for category, data in CASES.items():
        for condition, extra in [("omitted", ""), ("prose", data["fact"]),
                                 ("structured", json.dumps(data["structured"]))]:
            for prompt, answer in data["tests"]:
                card = f"{data['product']} {extra}".strip()
                rows.append({"category": category, "condition": condition,
                             "expected": "unknown" if condition == "omitted" else answer,
                             "prompt": "Use only the supplied product facts. Reply yes, no or unknown. "
                                       "Use unknown if evidence is insufficient. Cite the deciding fact. "
                                       f"Product facts — {card}\n\n{prompt}"})
    random.Random(seed).shuffle(rows)
    return {f"T{i:02}": row for i, row in enumerate(rows, 1)}


def prepare(directory, seed):
    directory.mkdir(parents=True, exist_ok=False)
    rows = trials(seed)
    prompts = [f"## {k}\n\n{v['prompt']}" for k, v in rows.items()]
    (directory / "prompts.md").write_text("\n\n".join(prompts) + "\n", encoding="utf8")
    (directory / "key.json").write_text(json.dumps(rows, indent=2), encoding="utf8")
    with (directory / "answers.csv").open("w", newline="", encoding="utf8") as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)
        for k in rows:
            writer.writerow([k, "", "1", "", ""])


def score(directory):
    rows = json.loads((directory / "key.json").read_text(encoding="utf8"))
    groups, seen = defaultdict(Counter), set()
    with (directory / "answers.csv").open(newline="", encoding="utf-8-sig") as f:
        for i, row in enumerate(csv.DictReader(f), 2):
            if not row.get("answer", "").strip():
                continue
            trial, agent, run, answer = [row[k].strip() for k in HEADER[:4]]
            answer = answer.lower()
            if not agent or not run or answer not in STATES or trial not in rows:
                raise ValueError(f"Invalid answer row {i}. Check trial, agent, run and yes/no/unknown.")
            identity = (trial, agent, run)
            if identity in seen:
                raise ValueError(f"Duplicate answer on row {i}.")
            seen.add(identity)
            test = rows[trial]
            stats = groups[(agent, run, test["condition"])]
            stats["recorded"] += 1
            if answer == test["expected"]:
                stats["correct"] += 1
            elif test["expected"] == "unknown":
                stats["unsupported"] += 1
            elif answer == "unknown":
                stats["missed"] += 1
            else:
                stats["wrong"] += 1
    if not groups:
        raise ValueError("No agent answers recorded yet.")
    for agent, run in {x[:2] for x in groups}:
        for c in ("omitted", "prose", "structured"):
            groups[(agent, run, c)]["planned"] = sum(t["condition"] == c for t in rows.values())
    return [{"agent": k[0], "run": k[1], "condition": k[2],
             **{field: v[field] for field in ("planned", "recorded", "correct", "unsupported", "missed", "wrong")}}
            for k, v in sorted(groups.items())]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["prepare", "score"])
    parser.add_argument("directory", type=Path)
    parser.add_argument("--seed", type=int, default=17)
    args = parser.parse_args()
    try:
        if args.mode == "prepare":
            prepare(args.directory, args.seed)
            print(f"12 trial prompts ready in {args.directory}. Record real answers in answers.csv.")
        else:
            print(json.dumps(score(args.directory), indent=2))
    except (OSError, ValueError, KeyError, AttributeError, csv.Error) as exc:
        parser.error(str(exc))
