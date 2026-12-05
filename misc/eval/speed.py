"""Messages per second of ``pseudonymise`` against a table of N records.

Usage::

    python misc/eval/speed.py                        # 200, 2000 records, encrypted store
    python misc/eval/speed.py --sizes 200 2000 20000 --messages 30 --no-encrypt

Builds a synthetic table of N invented people and e-mail addresses in a throw-away
project directory, then times ``pseudonymise`` of short messages that mention a few of them
(``learn=True``, the pseudonymiser's own table) and ``nyms.text.pseudonymise_text`` with
``learn=False`` (a read-only overlay over the table). Nothing touches the user's data dir.
"""

from __future__ import annotations

import argparse
import os
import tempfile
import time

from nyms import Pseudonymiser

FIRST = "Alder Birch Cedar Dune Ember Flint Grove Heath Iris Juno Kestrel Linden Moss Nova Onyx".split()
LAST = "Brook Field Glen Hill Marsh Ridge Stone Vale Wood Reed Cliff Dell".split()


def person(i: int) -> str:
    return f"{FIRST[i % len(FIRST)]}{i} {LAST[(i // len(FIRST)) % len(LAST)]}{i}"


def run(n: int, *, messages: int, encrypt: bool) -> dict:
    from nyms import text as nt

    with tempfile.TemporaryDirectory() as root:
        os.environ["HOME"] = os.environ["XDG_DATA_HOME"] = os.environ[
            "XDG_CONFIG_HOME"
        ] = root
        os.environ["NYMS_KEY"] = "k" * 32
        nt._cache.clear()
        if (
            encrypt
        ):  # the project's own settings decide: write them before the first use
            from nyms.settings import settings_path

            path = settings_path("speed")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('{"encrypt": true}')
        p, _ = nt._pseudonymiser("speed", {})
        for i in range(n):
            p.mapping.add("PERSON", person(i))
        texts = [
            f"{person(i * 7 % n)} wrote to {person(i * 11 % n)} about invoice {i}."
            for i in range(messages)
        ]
        t0 = time.perf_counter()
        for t in texts:
            p.pseudonymise(t)
        learn = time.perf_counter() - t0
        t0 = time.perf_counter()
        for t in texts:
            nt.pseudonymise_text(t, project="speed", learn=False)
        dry = time.perf_counter() - t0
        return {
            "records": n,
            "pseudonymise_msg_per_s": round(messages / learn, 1),
            "learn_false_msg_per_s": round(messages / dry, 1),
        }


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sizes", type=int, nargs="+", default=[200, 2000])
    ap.add_argument("--messages", type=int, default=20)
    ap.add_argument("--no-encrypt", action="store_true")
    a = ap.parse_args(argv)
    for n in a.sizes:
        print(run(n, messages=a.messages, encrypt=not a.no_encrypt), flush=True)


if __name__ == "__main__":
    main()
