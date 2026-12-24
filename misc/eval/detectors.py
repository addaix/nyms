"""False negatives and false positives of each detection set-up, on a labelled synthetic set.

Usage::

    python misc/eval/detectors.py                       # every set-up, all messages
    python misc/eval/detectors.py --setups deterministic deterministic+claude --limit 10
    python misc/eval/detectors.py --replay out/         # recompute from saved spans, no calls
    python misc/eval/detectors.py --setups deterministic --data misc/eval/data/da_synthetic.json

The set (``misc/eval/data/comms_synthetic.json``, invented, no real person) is short
messages in the shape of e-mail, Slack, Discord and WhatsApp, mostly English, some Danish and
French. Each message lists its ``sensitive`` strings with a type (people, e-mail, phone,
address, identifier numbers, IBAN, credentials) and ``optional`` strings that are neither
required nor counted as false positives (organisations, public places, dates, URLs).
``misc/eval/data/da_synthetic.json`` is its Danish counterpart, 100 messages.

Measure, per message, with a fresh in-memory mapping and ``Policy.identifiers()``:

- every occurrence of a sensitive string is a **gold occurrence**. It is **caught** when
  every letter and digit of it lies inside a replaced span (mapped back to the original
  text, stage-2 spans included), **partly caught** when some do, **missed** when none do.
  A false negative (a leak) is anything not fully caught.
- a replaced span that overlaps no gold or optional occurrence is a **false positive**.

Reported per set-up: recall (caught / gold), partial, missed, false positives, precision
(replaced spans touching a labelled string / all replaced spans), recall per type, seconds
per message, and model failures.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from nyms import Policy, Pseudonymiser
from nyms.detection import detection_detectors
from nyms.errors import DeidentificationError

HERE = Path(__file__).parent
DATA = HERE / "data" / "comms_synthetic.json"
DEFAULT_SETUPS = (
    "deterministic",
    "claude",
    "deterministic+claude",
    "local",
    "deterministic+local",
    "jev",
    "deterministic+jev",
)
WORKERS = {"claude": 4, "jev": 4, "local": 1, "deterministic": 8}


def occurrences(
    text: str, value: str, *, genitive: bool = False
) -> list[tuple[int, int]]:
    """Where *value* stands in *text* as whole words, with *genitive* also before its ``s``
    ("Storm" in "Storms mor"), which is not part of what is found."""
    left = r"(?<![\w])" if re.match(r"\w", value) else ""
    right = r"(?![\w])" if re.search(r"\w$", value) else ""
    if right and genitive:
        right = r"(?=s?(?![\w]))"
    return [
        (m.start(), m.end()) for m in re.finditer(left + re.escape(value) + right, text)
    ]


def to_original(result) -> list[tuple[int, int, str, str]]:
    """Every replaced span in original-text coordinates: ``(start, end, type, detector)``."""
    stage1 = sorted(((s.start, s.end, sur) for s, sur in result.replacements))
    out = [(s.start, s.end, s.entity_type, s.detector) for s, _ in result.replacements]

    def back(pos: int, *, end: bool) -> int:
        shift = 0
        for a, b, sur in stage1:
            na = a + shift
            nb = na + len(sur)
            if pos < na:
                break
            if pos < nb or (end and pos == nb):
                return b if end else a  # inside a surrogate: the whole original span
            shift += len(sur) - (b - a)
        return pos - shift

    for s, _ in result.post_replacements:
        out.append(
            (back(s.start, end=False), back(s.end, end=True), s.entity_type, s.detector)
        )
    return out


def score_message(msg: dict, spans: list[tuple[int, int, str, str]]) -> dict:
    text = msg["text"]
    covered = set()
    for a, b, *_ in spans:
        covered.update(range(a, b))
    optional = [o for value in msg["optional"] for o in occurrences(text, value)]
    gold, labelled = [], list(optional)
    for item in msg["sensitive"]:
        person = item["type"] == "PERSON"
        exact = occurrences(text, item["text"])
        for a, b in occurrences(text, item["text"], genitive=person):
            # "Karen" in "Karens Køkken", an optional café, is no person in the genitive
            if (a, b) not in exact and any(x <= a and b < y for x, y in optional):
                continue
            gold.append((a, b, item["type"], item["text"]))
            labelled.append((a, b))
    # an occurrence inside a longer gold one ("Hartvig" in "Dagny Hartvig") is that one
    gold = [
        g
        for g in gold
        if not any(
            o[0] <= g[0] and g[1] <= o[1] and (o[0], o[1]) != (g[0], g[1])
            for o in gold
        )
    ]
    rows = []
    for a, b, etype, value in gold:
        chars = [i for i in range(a, b) if text[i].isalnum()]
        n_in = sum(1 for i in chars if i in covered)
        status = "caught" if n_in == len(chars) else ("partial" if n_in else "missed")
        rows.append({"type": etype, "text": value, "status": status})
    fps = [
        text[a:b]
        for a, b, *_ in spans
        if not any(a < lb and la < b for la, lb in labelled)
    ]
    touching = sum(
        1 for a, b, *_ in spans if any(a < lb and la < b for la, lb in labelled)
    )
    return {
        "gold": rows,
        "false_positives": fps,
        "n_spans": len(spans),
        "touching": touching,
    }


def run_setup(
    setup: str, messages: list[dict], *, outdir: Path | None, generators=None
) -> dict:
    detectors, post = detection_detectors(setup)
    if (
        generators is not None
    ):  # a judge's candidate generators: compare before and after
        for d in (*detectors, *post):
            if hasattr(d, "generators"):
                d.generators = generators
    kind = setup.split("+")[-1]

    def one(msg):
        p = Pseudonymiser(
            store={},
            detectors=detectors,
            post_detectors=post,
            policy=Policy.identifiers(),
        )
        t0 = time.time()
        try:
            r = p.pseudonymise(msg["text"])
        except DeidentificationError as e:
            return {"id": msg["id"], "error": str(e), "seconds": time.time() - t0}
        return {
            "id": msg["id"],
            "spans": to_original(r),
            "seconds": time.time() - t0,
        }

    with ThreadPoolExecutor(WORKERS.get(kind, 2)) as ex:
        runs = list(ex.map(one, messages))
    if outdir:
        outdir.mkdir(parents=True, exist_ok=True)
        (outdir / f"{setup}.json").write_text(
            json.dumps(runs, ensure_ascii=False, indent=1)
        )
    return summarise(setup, messages, runs)


def summarise(setup: str, messages: list[dict], runs: list[dict]) -> dict:
    by_id = {m["id"]: m for m in messages}
    tally = {"caught": 0, "partial": 0, "missed": 0}
    per_type: dict[str, dict] = {}
    fps: list[str] = []
    n_spans = touching = errors = 0
    misses: list[str] = []
    secs = []
    for run in runs:
        secs.append(run["seconds"])
        msg = by_id[run["id"]]
        if "error" in run:  # a failed run returns nothing: count every gold item missed
            errors += 1
            spans = []
        else:
            spans = [tuple(s) for s in run["spans"]]
        s = score_message(msg, spans)
        for row in s["gold"]:
            tally[row["status"]] += 1
            t = per_type.setdefault(row["type"], {"caught": 0, "total": 0})
            t["total"] += 1
            t["caught"] += row["status"] == "caught"
            if row["status"] != "caught":
                misses.append(f"{run['id']}:{row['status']}:{row['text']}")
        fps.extend(f"{run['id']}:{x}" for x in s["false_positives"])
        n_spans += s["n_spans"]
        touching += s["touching"]
    gold = sum(tally.values())
    return {
        "setup": setup,
        "messages": len(runs),
        "gold": gold,
        "recall": round(tally["caught"] / gold, 3) if gold else None,
        "partial": tally["partial"],
        "missed": tally["missed"],
        "false_positives": len(fps),
        "precision": round(touching / n_spans, 3) if n_spans else None,
        "recall_by_type": {
            k: f"{v['caught']}/{v['total']}" for k, v in sorted(per_type.items())
        },
        "seconds_per_message": round(sum(secs) / max(len(secs), 1), 2),
        "failures": errors,
        "misses": misses,
        "false_positive_texts": fps,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--setups", nargs="*", default=list(DEFAULT_SETUPS))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument(
        "--data", type=Path, default=DATA, help="labelled set (default: comms)"
    )
    ap.add_argument(
        "--out", type=Path, default=None, help="save per-message spans here"
    )
    ap.add_argument(
        "--replay", type=Path, default=None, help="score saved spans, no calls"
    )
    ap.add_argument("--markdown", action="store_true", help="print the summary table")
    ap.add_argument(
        "--generators",
        choices=("base", "default"),
        help="the candidate generators of a judge (jev): base is without whole addresses",
    )
    args = ap.parse_args(argv)
    messages = json.loads(args.data.read_text("utf-8"))
    if args.limit:
        messages = messages[: args.limit]
    generators = None
    if args.generators:
        from nyms.model_detect import BASE_GENERATORS, DEFAULT_GENERATORS

        generators = {"base": BASE_GENERATORS, "default": DEFAULT_GENERATORS}[
            args.generators
        ]
    results = []
    for setup in args.setups:
        if args.replay:
            runs = json.loads((args.replay / f"{setup}.json").read_text("utf-8"))
            ids = {m["id"] for m in messages}
            res = summarise(setup, messages, [r for r in runs if r["id"] in ids])
        else:
            res = run_setup(setup, messages, outdir=args.out, generators=generators)
        results.append(res)
        print(
            json.dumps(
                {
                    k: v
                    for k, v in res.items()
                    if k not in ("misses", "false_positive_texts")
                },
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
    if args.markdown:
        print(markdown(results))
    else:
        print(json.dumps(results, ensure_ascii=False, indent=1))


def markdown(results: list[dict]) -> str:
    """The summary table, one row per set-up."""
    types = sorted({t for r in results for t in r["recall_by_type"]})
    head = ["detection", "recall", "partial", "missed", "false positives", "precision",
            "s/message", *types]  # fmt: skip
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in results:
        row = [f"`{r['setup']}`", f"{r['recall']:.3f}", str(r["partial"]), str(r["missed"]),
               str(r["false_positives"]), f"{r['precision']:.3f}",
               str(r["seconds_per_message"])]  # fmt: skip
        row += [r["recall_by_type"].get(t, "") for t in types]
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


if __name__ == "__main__":
    main()
