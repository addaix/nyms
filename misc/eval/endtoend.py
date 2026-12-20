"""Local pseudonymisation plus cloud reasoning, end to end: does the task survive?

The pattern: a local step pseudonymises, a cloud model reasons on the pseudonymised text, the
local step puts the originals back. This script runs synthetic letters and messages through
it and scores each task against the *same task on the original text*, per task type, with the
date shift on and off::

    python misc/eval/endtoend.py                              # fake cloud model: the harness itself
    python misc/eval/endtoend.py --detection deterministic+local   # a local detection set-up
    python misc/eval/endtoend.py --cloud aix:claude-cli/haiku      # a real cloud model (a manual run)
    python misc/eval/endtoend.py --cloud aix:claude-cli/haiku --floor   # and its noise floor

Steps, per document and per policy (``shift``: ``Policy.narrative()``, dates moved by the
keyed offset; ``token``: dates replaced by a token):

1. ``Pseudonymiser.pseudonymise`` (detection set-up chosen with ``--detection``);
2. the cloud model does a task on the pseudonymised text;
3. ``reidentify`` on its answer;
4. the same task on the original text, and a score of (3) against it.

Tasks and scores (all deterministic, so a run is comparable with the last):

- ``summary``: F1 of the content words (lower-cased, 4+ letters) of the two summaries;
- ``deadlines``: F1 of the set of dates the answer lists (read with the date parser, so
  ``3 March 2026`` and ``2026-03-03`` are one date);
- ``reply``: F1 of the content words of a drafted reply, and ``kept_names``, the fraction of
  the original's person names the reply still addresses after re-identification.

With ``--floor``, a ``floor`` row scores each task run a second time on the original text
against the first: what a model's own variation costs, the line to read the other rows
against (a deterministic model, like the fake, gives 1.0). It has no ``kept_names``: that
column counts names in one answer, which is no comparison of two. The answers on the original text
are asked once per document and task, shared by every policy.

Also reported per policy: ``leaks`` (documents where an original value from the mapping
survives in the text sent to the cloud model) and ``unmatched`` (tokens in the answers that
nothing could restore). The default cloud backend is a **fake** (a rule-based stand-in that
reads dates and copies sentences), so the harness runs offline and free; it shows that the
plumbing round-trips and gives a ceiling. A real model is ``--cloud aix:<model>``, a paid or
subscription call, and a manual run (nyms#31).

Data: ``tests/fixtures/*.md`` and the comms set in ``misc/eval/data``, all synthetic.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from collections import defaultdict
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path

from nyms import Policy, Pseudonymiser
from nyms.detection import detection_detectors
from nyms.quasi import date_spans, parse_date_text

HERE = Path(__file__).resolve().parents[2]
FIXTURES = sorted((HERE / "tests" / "fixtures").glob("*.md"))
COMMS = HERE / "misc" / "eval" / "data" / "comms_synthetic.json"
KEY = b"nyms-endtoend-eval-fixed-key-32b"
MIN_WORD = 4
#: a message needs this many date mentions to be a deadline-extraction case
MIN_DATES = 1

TASKS = {
    "summary": "Summarise this text in two or three sentences.",
    "deadlines": "List every date in this text that is a deadline or an event date, one per line, as written.",
    "reply": "Draft a short, polite reply to the sender of this text. Address them by name.",
}

Cloud = Callable[[str, str], str]  # (task prompt, text) -> answer


# --------------------------------------------------------------------------- cloud backends


def fake_cloud(task: str, text: str) -> str:
    """A rule-based stand-in for the cloud model: summary = first two sentences, deadlines =
    the dates it can read, reply = a greeting to the first capitalised name or token."""
    if task == "summary":
        sentences = re.split(r"(?<=[.!?])\s+", " ".join(text.split()))
        return " ".join(sentences[:2])
    if task == "deadlines":
        return "\n".join(s.text for s in date_spans(text))
    first = re.search(
        r"\[[A-Z_]+_\d+\]|##[A-Z_]+_\w+##|\b[A-Z][a-z]+ [A-Z][a-z]+\b", text
    )
    who = first.group(0) if first else "there"
    body = re.sub(r"\s+", " ", text)[:160]
    return (
        f"Dear {who},\n\nThank you for your message ({body}...). We will reply shortly."
    )


def aix_cloud(spec: str) -> Cloud:
    """A real model through ``aix.chat`` (``aix:<model>``): sends the text it is given, to a
    provider, so only ever the pseudonymised text. A manual run.

    The environment is the one at creation time, restored around each call: ``main`` points
    ``HOME`` at a temporary folder so nyms touches no user data, and a provider's login
    (the Claude Code CLI's, for ``claude-cli/`` models) lives under the real ``HOME``.
    """
    from aix import chat  # imported late: the fake path needs no extra package

    model = spec.split(":", 1)[1]
    env = dict(os.environ)

    def run(task: str, text: str) -> str:
        with _environ(env):
            return str(chat(f"{TASKS[task]}\n\n<<<\n{text}\n>>>", model=model))

    return run


@contextmanager
def _environ(env: dict[str, str]):
    """``os.environ`` is *env* inside the block, and what it was before after it."""
    saved = dict(os.environ)
    os.environ.clear()
    os.environ.update(env)
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(saved)


def make_cloud(spec: str) -> Cloud:
    return fake_cloud if spec == "fake" else aix_cloud(spec)


# --------------------------------------------------------------------------- scoring


def words(text: str) -> set[str]:
    return {w for w in re.findall(r"[^\W\d_]+", text.casefold()) if len(w) >= MIN_WORD}


def f1(a: set, b: set) -> float:
    if not a and not b:
        return 1.0
    hit = len(a & b)
    if not hit:
        return 0.0
    p, r = hit / len(a), hit / len(b)
    return 2 * p * r / (p + r)


def date_set(text: str) -> set:
    out = set()
    for s in date_spans(text):
        parsed = parse_date_text(s.text)
        out.add(parsed[0] if parsed else s.text)
    return out


def score(task: str, got: str, want: str, names: list[str]) -> dict[str, float]:
    if task == "deadlines":
        return {"deadlines": f1(date_set(got), date_set(want))}
    if task == "summary":
        return {"summary": f1(words(got), words(want))}
    kept = [n for n in names if n.casefold() in got.casefold()]
    return {
        "reply": f1(words(got), words(want)),
        "kept_names": len(kept) / len(names) if names else 1.0,
    }


# --------------------------------------------------------------------------- the run


def documents(limit: int = 0) -> list[tuple[str, str]]:
    docs = [(p.stem, p.read_text("utf-8")) for p in FIXTURES]
    docs += [(m["id"], m["text"]) for m in json.loads(COMMS.read_text("utf-8"))]
    return docs[:limit] if limit else docs


def policies() -> dict[str, Callable[[], Policy]]:
    return {
        "shift": Policy.narrative,
        "token": lambda: Policy.narrative(actions={}),
    }


def run(
    docs: list[tuple[str, str]],
    *,
    cloud: Cloud,
    detection: str = "deterministic",
    floor: bool = False,
) -> dict:
    """``{policy: {metric: mean}}`` plus counts, over *docs*; with *floor*, also a
    ``floor`` row: each task asked again on the original text, scored against the first."""
    totals: dict[str, dict] = {}
    wanted: dict[tuple[int, str], str] = {}  # the task on the original text, asked once

    def want(i: int, task: str, text: str) -> str:
        if (i, task) not in wanted:
            wanted[i, task] = cloud(task, text)
        return wanted[i, task]

    names_of: dict[int, list[str]] = {}
    for pname, make_policy in policies().items():
        acc: dict[str, list[float]] = defaultdict(list)
        leaks = unmatched = 0
        for i, (_, text) in enumerate(docs):
            first, then = detection_detectors(detection)
            p = Pseudonymiser(
                store={},
                key=KEY,
                policy=make_policy(),
                detectors=first,
                post_detectors=then,
            )
            res = p.pseudonymise(text)
            names = [
                r.original for r in p.mapping.records() if r.entity_type == "PERSON"
            ]
            names_of.setdefault(i, names)
            leaks += bool(p.check(res.text))
            for task in TASKS:
                back = p.reidentify(cloud(task, res.text))
                unmatched += len(back.unmatched)
                for metric, value in score(
                    task, back.text, want(i, task, text), names
                ).items():
                    acc[metric].append(value)
        row = {k: round(sum(v) / len(v), 3) for k, v in acc.items()}
        row.update(documents=len(docs), leaks=leaks, unmatched=unmatched)
        totals[pname] = row
    if floor:
        acc = defaultdict(list)
        for i, (_, text) in enumerate(docs):
            for task in TASKS:
                again = cloud(task, text)
                # the names only feed kept_names, which the floor leaves out; they are the
                # first policy's (detection is the same in both)
                for metric, value in score(
                    task, again, want(i, task, text), names_of.get(i, [])
                ).items():
                    if metric != "kept_names":
                        acc[metric].append(value)
        row = {k: round(sum(v) / len(v), 3) for k, v in acc.items()}
        totals["floor"] = {**row, "documents": len(docs)}
    return totals


def markdown(totals: dict) -> str:
    cols = [
        "summary",
        "deadlines",
        "reply",
        "kept_names",
        "leaks",
        "unmatched",
        "documents",
    ]
    lines = ["| policy | " + " | ".join(cols) + " |", "|---" * (len(cols) + 1) + "|"]
    for pname, row in totals.items():
        lines.append(
            f"| {pname} | " + " | ".join(str(row.get(c, "")) for c in cols) + " |"
        )
    return "\n".join(lines)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--cloud", default="fake", help="'fake' (default) or 'aix:<model>'")
    ap.add_argument("--detection", default="deterministic")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument(
        "--floor",
        action="store_true",
        help="also run each task twice on the original text: the model's noise floor",
    )
    ap.add_argument("--out", type=Path, help="write the JSON result here")
    a = ap.parse_args(argv)
    # made before the isolation below, so a real model keeps the real environment
    cloud = make_cloud(a.cloud)
    # nothing here may touch the user's data dir
    with tempfile.TemporaryDirectory() as root:
        os.environ.update(HOME=root, XDG_DATA_HOME=root, XDG_CONFIG_HOME=root)
        totals = run(
            documents(a.limit), cloud=cloud, detection=a.detection, floor=a.floor
        )
    print(markdown(totals))
    if a.out:
        a.out.write_text(json.dumps(totals, indent=1), "utf-8")


if __name__ == "__main__":
    sys.exit(main())
