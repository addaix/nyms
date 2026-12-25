"""Per-project settings: how a project pseudonymises when the caller says nothing more.

A project's settings say which detection runs (:mod:`nyms.detection`), which surrogate form
is issued, which policy decides, and whether the mapping is encrypted at rest. They live in
``<config dir>/projects/<project>.json`` (``~/.config/nyms/projects/``), are written by
:func:`configure` (or ``nyms configure``), and are read by :func:`pseudonymiser`, which the
functions other programs call (:mod:`nyms.text`) and the CLI use. Callers then pass only the project
name, and every caller of one project issues the same surrogates.

Keys and defaults (:data:`DEFAULTS`): ``detection`` ``"deterministic"``, ``strategy``
``"counter"``, ``policy`` ``"default"``, ``encrypt`` ``False``, ``claude_model``,
``local_model``, ``jev_model``, ``gliner_model``, ``ollama_url`` (``None``: the backend's default), ``names``
(the parties you know).

Choose the strategy before the first text is processed: the mapping keeps every surrogate it
issued, so changing it later leaves a project with two surrogate forms.

>>> sorted(DEFAULTS)[:3]
['claude_model', 'detection', 'encrypt']
"""

from __future__ import annotations

import json
from pathlib import Path

from nyms.keys import _check_project_name, config_dir

DEFAULTS: dict = {
    "detection": "deterministic",
    "strategy": "counter",
    "policy": "default",
    "encrypt": False,
    "claude_model": None,
    "local_model": None,
    "jev_model": None,
    "gliner_model": None,
    "ollama_url": None,
    "names": [],
}

#: The token strategies by name: what :func:`make_strategy` makes.
STRATEGIES = ("counter", "keyed-hash", "keyed-words", "random-words")


def settings_path(project: str) -> Path:
    _check_project_name(project)
    return config_dir() / "projects" / f"{project}.json"


def project_settings(project: str) -> dict:
    """The project's settings, defaults filled in."""
    path = settings_path(project)
    stored = json.loads(path.read_text("utf-8")) if path.exists() else {}
    return {**DEFAULTS, **stored}


def configure(project: str, **changes) -> dict:
    """Change some of a project's settings (``None`` values are ignored); returns them all."""
    from nyms.detection import parse_detection
    from nyms.policy import POLICIES

    unknown = set(changes) - set(DEFAULTS)
    if unknown:
        raise ValueError(
            f"unknown settings {sorted(unknown)}; known: {sorted(DEFAULTS)}"
        )
    changes = {k: v for k, v in changes.items() if v is not None}
    if "encrypt" in changes and not isinstance(changes["encrypt"], bool):
        raise ValueError(f"encrypt must be True or False, not {changes['encrypt']!r}")
    if isinstance(changes.get("names"), str):
        changes["names"] = [n.strip() for n in changes["names"].split(",") if n.strip()]
    if "names" in changes and not isinstance(changes["names"], (list, tuple)):
        raise ValueError(
            "names must be a list of names (or one comma-separated string)"
        )
    if "detection" in changes:
        parse_detection(changes["detection"])
    if changes.get("strategy", "counter") not in STRATEGIES:
        raise ValueError(
            f"unknown strategy {changes['strategy']!r}; one of {STRATEGIES}"
        )
    if changes.get("policy", "default") not in POLICIES:
        raise ValueError(
            f"unknown policy {changes['policy']!r}; one of {sorted(POLICIES)}"
        )
    path = settings_path(project)
    stored = json.loads(path.read_text("utf-8")) if path.exists() else {}
    stored.update(changes)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(stored, indent=2, sort_keys=True), "utf-8")
    return {**DEFAULTS, **stored}


def make_strategy(name: str, key_of):
    """A strategy object from its name; *key_of* is called only when the strategy is keyed."""
    from nyms.surrogates import Counter, KeyedHash, KeyedWords, RandomWords

    if name == "counter":
        return Counter()
    if name == "keyed-hash":
        return KeyedHash(key_of())
    if name == "keyed-words":
        return KeyedWords(key_of())
    if name == "random-words":
        return RandomWords()
    raise ValueError(f"unknown strategy {name!r}; one of {STRATEGIES}")


def pseudonymiser(project: str = "default", **overrides):
    """A :class:`nyms.Pseudonymiser` set up from the project's settings, *overrides* winning.

    Overrides use the settings' keys (``detection="deterministic"``, ``strategy=...``), plus
    ``store=`` and ``rootdir=`` for tests.
    """
    from nyms.core import Pseudonymiser
    from nyms.detection import detection_detectors
    from nyms.keys import resolve_key
    from nyms.policy import POLICIES

    store = overrides.pop("store", None)
    rootdir = overrides.pop("rootdir", None)
    s = {
        **project_settings(project),
        **{k: v for k, v in overrides.items() if v is not None},
    }
    names = [n for n in (s["names"] or []) if n and str(n).strip()]
    if isinstance(s["names"], str):
        names = [n.strip() for n in s["names"].split(",") if n.strip()]
    policy = POLICIES[s["policy"]]()
    if names:
        policy = policy.with_names(*names)
    detectors, post = detection_detectors(
        s["detection"],
        names=names,
        claude_model=s["claude_model"],
        local_model=s["local_model"],
        jev_model=s["jev_model"],
        gliner_model=s["gliner_model"],
        ollama_url=s["ollama_url"],
    )
    return Pseudonymiser(
        project,
        detectors=detectors,
        post_detectors=post,
        policy=policy,
        # from the start: a model detector is told the shape of this strategy's tokens
        strategy=make_strategy(s["strategy"], lambda: resolve_key(project)),
        names=names,
        store=store,
        rootdir=rootdir,
        encrypt=bool(s["encrypt"]),
    )
