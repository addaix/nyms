"""Build the Danish name lists from Statistics Denmark's published name tables.

Source: Statistics Denmark (Danmarks Statistik), "Navne" (https://www.dst.dk/da/Statistik/emner/borgere/navne):
the top first names and surnames of the whole population on 1 January of each year since
2002, and the top 50 first names given to newborns each year since 1985. Statistics Denmark
lets anyone reuse its published data, commercially or not, on terms equal to CC BY 4.0,
with the source named (https://www.dst.dk/en/Statistik/brug-statistikken/kildeangivelse).
The tables are not in StatBank (its documentation says so), so this script reads the same
page fragments the site's own name pages load.

Usage::

    python misc/data/dst_names.py nyms/data/names   # first_names_da_dst.txt, surnames_da_dst.txt

Only names in these top lists are kept: each one is held by thousands of people, so the
lists name no one. Names that are also common capitalised words (:data:`NOT_ONLY_NAMES`)
are left out: the gazetteer replaces a listed name wherever it starts with a capital, and
"Per-project", "Liv og død" or "Atlas Copco" are no persons. The surnames are written as data
(``nyms.detect.bundled_surnames``); no detector reads them yet (nyms#109).
"""

from __future__ import annotations

import argparse
import html
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://www.dst.dk"
#: the page fragment behind "Hvor mange hedder ..." (whole population, top 20 per list)
POPULATION = "{3095DBBE-2BB8-4798-A6AC-D145D49A01CD}"
POPULATION_PERIODS = "/site/dst/singlefiles/rendersublayout.aspx?layoutlang=da&controlid=topnavnehelebefolkningen"
#: the page fragment behind "Navne til nyfødte" (top 50 per sex per year)
NEWBORN = "{E53ECEF3-D45A-4245-9544-1DE42E43A5D6}"
NEWBORN_PERIODS = "/site/dst/singlefiles/rendersublayout.aspx?layoutlang=da&controlid=topnavnenyfoedte"
USER_AGENT = "nyms-name-lists/1 (build script; https://github.com/addaix/nyms)"
PAUSE_SECONDS = 1.0
#: names in the lists that are also everyday words written with a capital at a sentence
#: start, in a heading or in a product name (English "Per", Danish "Liv" life, "Mynte" mint,
#: "Silke" silk, "Anker" anchor, "Birk" birch, "Vilde" wild, "Ebbe" ebb, "Søs" sister,
#: "Viola", "Luna" as in Luna Park, English "Sander", "Merle", places and things "Augusta",
#: "Alba", "Carina", "Elmer"); and "Amaile", a misspelling in the source table
NOT_ONLY_NAMES = frozenset(
    {"Per", "Atlas", "Liv", "Mynte", "Silke", "Anker", "Birk"}
    | {"Vilde", "Ebbe", "Søs", "Viola", "Luna", "Amaile"}
    | {"Sander", "Merle", "Augusta", "Alba", "Carina", "Elmer"}
)
_NAME = re.compile(
    r"[A-ZÆØÅÄÖÜÉ][a-zæøåäöüéèáíóú]+(?:-[A-ZÆØÅÄÖÜÉ][a-zæøåäöüéèáíóú]+)?"
)


def _get(path: str, data: dict | None = None) -> str:
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(
        BASE + path, data=body, headers={"User-Agent": USER_AGENT}
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def periods(path: str) -> list[str]:
    """The option values of a fragment's period selector ("2026", "2025_2", ...)."""
    return re.findall(r'option value="([^"]+)"', _get(path))


def tables(control: str, period: str) -> dict[str, list[str]]:
    """``{heading: [name, ...]}`` of one period: Pigenavne, Drengenavne, Efternavne."""
    text = _get(
        f"/DstDk-Global/sider/ajax.aspx?controlid={urllib.parse.quote(control)}",
        {"p1": period},
    )
    cells = [
        html.unescape(c).strip() for c in re.sub(r"<[^>]+>", "\n", text).split("\n")
    ]
    cells = [c for c in cells if c]
    out: dict[str, list[str]] = {}
    heading = None
    for c in cells:
        if c in ("Pigenavne", "Drengenavne", "Efternavne"):
            heading = c
            out.setdefault(c, [])
        elif heading and _NAME.fullmatch(c) and c not in ("Nr", "Navn", "Antal"):
            out[heading].append(c)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("out", type=Path)
    args = ap.parse_args(argv)
    first, surnames = set(), set()
    for control, periods_path in (
        (POPULATION, POPULATION_PERIODS),
        (NEWBORN, NEWBORN_PERIODS),
    ):
        for period in periods(periods_path):
            for heading, names in tables(control, period).items():
                (surnames if heading == "Efternavne" else first).update(names)
            time.sleep(PAUSE_SECONDS)
    first -= NOT_ONLY_NAMES
    surnames -= NOT_ONLY_NAMES
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "first_names_da_dst.txt").write_text(
        " ".join(sorted(first)) + "\n", "utf-8"
    )
    (args.out / "surnames_da_dst.txt").write_text(
        " ".join(sorted(surnames)) + "\n", "utf-8"
    )
    print(f"{len(first)} first names, {len(surnames)} surnames", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
