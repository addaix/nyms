"""Model routes by data class: which kind of model may see which data, and on what terms.

Pseudonymisation lowers what a model provider receives; it does not make personal data
anonymous (ADR 0001), so where text may go still depends on what it is. This module reads a
small table (:data:`DEFAULT_TABLE_PATH`, a JSON file: data, not code) of **data classes**
(``public``, ``internal``, ``personal``, ``special``) against **routes** (``local``,
``confidential``, ``tenant``, ``contracted_cloud``, ``public_cloud``), each cell a rule:
``"send"``, ``"pseudonymise"`` (send only the pseudonymised text) or ``"forbid"``. Each class
also lists the controls that must be in place (a processing agreement, a measured detector
recall, a key held locally...). The research behind the table is in
``docs/research/privacy-toolkit-2026-12-04.md``; a client's own scheme replaces it with
``table=``.

Which provider, plan and account counts as which route changes month to month, so it is not
in this table: classify the route yourself, with its date.

>>> route_rule("personal", "contracted_cloud")
'pseudonymise'
>>> route_rule("special", "public_cloud")
'forbid'
>>> d = check_route("personal", "contracted_cloud", controls={"processing_agreement"})
>>> d.allowed, d.pseudonymise, "key_held_locally" in d.missing
(False, True, True)
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

DEFAULT_TABLE_PATH = Path(__file__).parent / "data" / "routes.json"
RULES = ("send", "pseudonymise", "forbid")


@lru_cache(maxsize=4)
def load_table(path: str | Path = DEFAULT_TABLE_PATH) -> dict:
    """The routes table at *path* (JSON), checked: every rule is one of :data:`RULES` and
    every route is declared."""
    return validate_table(json.loads(Path(path).read_text("utf-8")))


def validate_table(table: Mapping) -> Mapping:
    """*table*, if every rule is one of :data:`RULES`, every route is declared and
    ``unclassified_is`` names a class; else ``ValueError`` (a misspelt "Forbid" must not read
    as allowed)."""
    routes = set(table["routes"])
    for name, cls in table["classes"].items():
        for route, rule in cls["routes"].items():
            if route not in routes or rule not in RULES:
                raise ValueError(
                    f"routes table: class {name!r} has {route!r}: {rule!r}"
                )
    if table.get("unclassified_is") not in table["classes"]:
        raise ValueError("routes table: unclassified_is must name a class")
    return table


def route_rule(
    data_class: str | None, route: str, *, table: Mapping | None = None
) -> str:
    """``"send"``, ``"pseudonymise"`` or ``"forbid"`` for *data_class* on *route*. Data with no
    class is treated as the table's ``unclassified_is`` class (fail closed); a route the class
    does not list is forbidden; an unknown route raises."""
    t = load_table() if table is None else validate_table(table)
    if route not in t["routes"]:
        raise ValueError(f"unknown route {route!r}; one of {t['routes']}")
    cls = t["classes"].get(data_class or t["unclassified_is"])
    if cls is None:
        raise ValueError(
            f"unknown data class {data_class!r}; one of {sorted(t['classes'])}"
        )
    return cls["routes"].get(route, "forbid")


@dataclass(frozen=True)
class RouteDecision:
    """What :func:`check_route` decided."""

    allowed: bool
    pseudonymise: bool  # the text must be pseudonymised before it goes
    rule: str
    missing: tuple[str, ...]  # controls the class requires and the caller did not show


def check_route(
    data_class: str | None,
    route: str,
    *,
    controls: Iterable[str] = (),
    table: Mapping | None = None,
) -> RouteDecision:
    """Whether *data_class* may go to *route* given the *controls* in place: allowed only when
    the rule is not ``forbid`` and every control the class requires is among *controls*.

    >>> check_route("public", "public_cloud").allowed
    True
    """
    t = load_table() if table is None else validate_table(table)
    rule = route_rule(data_class, route, table=t)
    required = t["classes"][data_class or t["unclassified_is"]]["controls"]
    missing = tuple(c for c in required if c not in set(controls))
    allowed = rule in ("send", "pseudonymise") and not missing
    return RouteDecision(allowed, rule == "pseudonymise", rule, missing)
