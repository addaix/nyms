"""Whole-address candidate recall on a held-out set, and precision on the comms set (nyms#42).

``data/address_heldout.json`` holds addresses the generators were not tuned on (the author of
:mod:`nyms.addresses` developed against the seven of the comms set): US ordinal and abbreviated
streets, suffix-less names, Nordic and German two-word and prefixed names, Swedish and Norwegian
postcodes, localities of more than two parts; and ``negative`` prose that must propose nothing.

- **recall**: the share of held-out addresses some candidate holds whole (every letter and
  digit of the address; extra text around it is not penalised here);
- **precision on the comms set**: the share of the address generator's candidates there that
  touch labelled text (the bar is 0.97);
- **held-out noise**: candidates on the negative prose (must be 0).

Usage::

    python misc/eval/addresses.py [--json]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

from detectors import DATA, occurrences  # noqa: E402

from nyms.addresses import address_candidates  # noqa: E402

HELDOUT = HERE / "data" / "address_heldout.json"
#: Written by the adversarial reviewer, not by the author of the generators: the honest figure.
INDEPENDENT = HERE / "data" / "address_independent.json"


def _holds(text: str, address: str, cands) -> bool:
    for a, b in occurrences(text, address):
        chars = [i for i in range(a, b) if text[i].isalnum()]
        if any(all(c.start <= i < c.end for i in chars) for c in cands):
            return True
    return False


def measure(path: Path = HELDOUT) -> dict:
    held = json.loads(path.read_text(encoding="utf-8"))
    by_lang: dict[str, list[int]] = {}
    missed = []
    for item in held["positive"]:
        hit = _holds(item["text"], item["address"], address_candidates(item["text"]))
        row = by_lang.setdefault(item["lang"], [0, 0])
        row[0] += hit
        row[1] += 1
        if not hit:
            missed.append(item["id"])
    total = sum(t for _, t in by_lang.values())
    got = sum(c for c, _ in by_lang.values())
    noise = sum(len(address_candidates(n["text"])) for n in held["negative"])
    n_cands = touching = 0
    for msg in json.loads(DATA.read_text()):
        text = msg["text"]
        labelled = []
        for item in msg["sensitive"]:
            labelled += occurrences(text, item["text"])
        for value in msg["optional"]:
            labelled += occurrences(text, value)
        for c in address_candidates(text):
            n_cands += 1
            touching += any(c.start < b and a < c.end for a, b in labelled)
    return {
        "heldout_recall": round(got / total, 3),
        "heldout_by_lang": {k: f"{c}/{t}" for k, (c, t) in sorted(by_lang.items())},
        "heldout_missed": missed,
        "heldout_noise_candidates": noise,
        "comms_precision": round(touching / n_cands, 3) if n_cands else None,
        "comms_candidates": n_cands,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    result = {
        **measure(),
        "independent": {
            k: v for k, v in measure(INDEPENDENT).items() if k.startswith("heldout")
        },
    }
    print(json.dumps(result, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
