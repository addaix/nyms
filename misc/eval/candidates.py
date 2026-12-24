"""Candidate recall of the judge's candidate generators, with no model call.

A judging detector (:class:`nyms.model_detect.JevDetector`) can only replace what a generator
proposed, so its recall is bounded by the candidates'. This measures that bound on the labelled
synthetic set (``data/comms_synthetic.json``): a gold occurrence is **covered** when one
candidate holds every letter and digit of it. Reported per type, for the base generators
(capitalised sequences, handles, long numbers) and for the default set (plus whole street
addresses), with how many candidates each makes and how many touch no labelled text (the cost
a judge pays, one question each).

Usage::

    python misc/eval/candidates.py          # a table
    python misc/eval/candidates.py --json
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

from detectors import DATA, occurrences  # noqa: E402

from nyms.model_detect import BASE_GENERATORS, DEFAULT_GENERATORS, candidate_spans  # noqa: E402


def measure(messages: list[dict], generators) -> dict:
    covered: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    n = noise = 0
    for msg in messages:
        text = msg["text"]
        cands = candidate_spans(text, generators=generators)
        labelled = []
        for item in msg["sensitive"]:
            for a, b in occurrences(
                text, item["text"], genitive=item["type"] == "PERSON"
            ):
                labelled.append((a, b))
                chars = [i for i in range(a, b) if text[i].isalnum()]
                hit = any(all(c.start <= i < c.end for i in chars) for c in cands)
                covered[item["type"]][0] += hit
                covered[item["type"]][1] += 1
        for value in msg["optional"]:
            labelled.extend(occurrences(text, value))
        n += len(cands)
        noise += sum(
            not any(c.start < b and a < c.end for a, b in labelled) for c in cands
        )
    gold = sum(t for _, t in covered.values())
    return {
        "candidate_recall": round(sum(c for c, _ in covered.values()) / gold, 3),
        "by_type": {t: f"{c}/{total}" for t, (c, total) in sorted(covered.items())},
        "candidates": n,
        "candidates_on_unlabelled_text": noise,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    messages = json.loads(DATA.read_text())
    result = {
        "base": measure(messages, BASE_GENERATORS),
        "default": measure(messages, DEFAULT_GENERATORS),
    }
    if args.json:
        print(json.dumps(result, indent=1, ensure_ascii=False))
        return 0
    for name, r in result.items():
        print(
            f"{name}: candidate recall {r['candidate_recall']}, {r['candidates']} candidates "
            f"({r['candidates_on_unlabelled_text']} on unlabelled text)"
        )
        print("   " + ", ".join(f"{t} {v}" for t, v in r["by_type"].items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
