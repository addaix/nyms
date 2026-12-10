"""How identifying the text remains: the quasi-identifiers a run kept, and an optional model's guesses.

What a policy keeps (a job title, a rare event, a date, a town) can still identify, and
language models infer such links well (Staab et al. 2024). The run report lists the kept
spans; :func:`qi_report` says more: the kept quasi-identifiers by type and by the people
mentioned beside them, and, when given a *probe*, what a model guesses about those people
from the pseudonymised text alone.

The probe is the same seam as the model detectors, :data:`nyms.model_detect.Complete`
(``(system, user, schema) -> reply``). **Off by default.** The probe sees only the
pseudonymised text, but that text is still sensitive: use a local model
(:func:`local_probe`, which refuses a server that is not on this machine); a hosted one is
a choice to make knowingly.

>>> from nyms import Pseudonymiser
>>> r = Pseudonymiser(store={}, key=b"k" * 32).pseudonymise("Rasmus Jensen, born 3 March 1980, lives in 2200 Copenhagen N.")
>>> rep = qi_report(r)
>>> sorted(rep.kept_by_type)
['DATE', 'POSTCODE_CITY']
>>> rep.guesses
[]
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field

from nyms.errors import DeidentificationError
from nyms.core import bare_surrogate
from nyms.model_detect import (
    DEFAULT_LOCAL_MODEL,
    DEFAULT_OLLAMA_URL,
    Complete,
    is_loopback,
    ollama_complete,
)
from nyms.taxonomy import ENTITY_TYPES, QUASI, tier_of

#: Types whose kept spans are listed besides the taxonomy's quasi class and the direct and
#: credential tiers (amounts and organisations narrow a person down as well).
EXTRA_QUASI_TYPES = ("AMOUNT", "ORG")

PROBE_SYSTEM = """You assess how identifying a pseudonymised text still is. Real names, numbers and addresses were replaced by placeholders such as [PERSON_1] or ##PERSON_3f9a1c2b7d##; other details were kept.

For each placeholder that stands for a person, say who or what the kept details could point to: the person's likely identity, role, employer, town, age, or other attributes, and which kept detail in the text made you think so.

Rules:
- Base every guess on the text only; if the text does not support a guess, do not make it.
- "about" is the placeholder exactly as written; "basis" quotes the kept detail.
- "confidence" is between 0 and 1.
- If nothing can be inferred, return an empty list.

Answer with JSON only: {"guesses": [{"about": "...", "guess": "...", "basis": "...", "confidence": 0.0}]}"""

PROBE_USER = "Text:\n<<<\n{text}\n>>>"

PROBE_SCHEMA = {
    "type": "object",
    "properties": {
        "guesses": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "about": {"type": "string"},
                    "guess": {"type": "string"},
                    "basis": {"type": "string"},
                    "confidence": {"type": "number"},
                },
                "required": ["about", "guess"],
            },
        }
    },
    "required": ["guesses"],
}


@dataclass
class Guess:
    """One thing the probe model inferred."""

    about: str
    guess: str
    basis: str = ""
    confidence: float | None = None


@dataclass
class QiReport:
    """What :func:`qi_report` returns."""

    #: kept quasi-identifier texts by entity type
    kept_by_type: dict[str, list[str]] = field(default_factory=dict)
    #: for each person surrogate: the kept quasi-identifiers in the paragraphs it appears in
    per_person: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    #: what the probe inferred (empty without a probe)
    guesses: list[Guess] = field(default_factory=list)
    #: ``None`` when no probe ran
    probe: str | None = None
    #: the probe answered, but not in a form that could be read: "no guesses" would mislead
    probe_unparsed: bool = False
    #: kept spans left out because their text is not in the output as written (one held a
    #: replaced value, or a stage-2 detector rewrote inside it): listing them would leak
    unplaced: int = 0

    def to_dict(self) -> dict:
        return {
            "kept_by_type": self.kept_by_type,
            "per_person": {k: [list(x) for x in v] for k, v in self.per_person.items()},
            "guesses": [vars(g) for g in self.guesses],
            "probe": self.probe,
            "probe_unparsed": self.probe_unparsed,
            "unplaced": self.unplaced,
        }


def _is_identifying(entity_type: str) -> bool:
    """A kept span of this type is worth listing: a quasi-identifier, or something worse."""
    t = ENTITY_TYPES.get(entity_type)
    return (
        entity_type in EXTRA_QUASI_TYPES
        or tier_of(entity_type) <= 1
        or (t is not None and t.identifier_class == QUASI)
    )


def _find(needle: str, text: str) -> bool:
    """*needle* in *text* as whole words (a short text such as ``2022`` or ``IT`` must not
    match inside a longer word)."""
    return re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", text) is not None


def _paragraphs(text: str):
    for m in re.finditer(r"\S(?:.|\n(?!\s*\n))*", text):
        yield m.start(), m.end()


def _parse(reply) -> tuple[list[Guess], bool]:
    """``(guesses, readable)``: *readable* is false for a reply that is not the expected JSON."""
    if not isinstance(reply, str):
        return [], False
    try:
        data = json.loads(reply)
    except ValueError:
        m = re.search(r"\{.*\}", reply, re.S)
        try:
            data = json.loads(m.group(0)) if m else None
        except ValueError:
            data = None
    if not isinstance(data, dict) or not isinstance(data.get("guesses"), list):
        return [], False
    out = []
    for g in data["guesses"]:
        if isinstance(g, dict) and g.get("about") and g.get("guess"):
            conf = g.get("confidence")
            out.append(
                Guess(
                    str(g["about"]),
                    str(g["guess"]),
                    str(g.get("basis", "")),
                    float(conf) if isinstance(conf, (int, float)) else None,
                )
            )
    return out, True


def parse_guesses(reply) -> list[Guess]:
    """The guesses in a probe reply; a reply that is not the expected JSON gives none."""
    return _parse(reply)[0]


def qi_report(
    result, *, probe: Complete | None = None, name: str = "probe"
) -> QiReport:
    """The identifying details *result* kept, and with a *probe* what a model infers from them.

    Listed: kept quasi-identifiers (dates, postcodes, amounts, organisations) and any direct
    identifier a policy chose to keep. Only a span whose text is in the output exactly as
    written is listed (:attr:`QiReport.unplaced` counts the others), so the report never
    carries an original value a replacement removed from inside a kept span.

    Per person means: the details in the paragraphs where the person's surrogate appears,
    stage-2 people included (a text does not say which detail belongs to whom; proximity
    does). A text without blank lines is one paragraph, so every person gets every detail.

    The probe is given ``result.text``, the pseudonymised text, never the original. A probe
    failure raises :class:`~nyms.errors.DeidentificationError` naming no text, whatever the
    backend said. A reply that cannot be read sets :attr:`QiReport.probe_unparsed`.
    """
    report = QiReport()
    out = result.text
    placed: list = []
    for k in result.kept:
        if not _is_identifying(k.entity_type):
            continue
        if not _find(k.text, out):
            report.unplaced += 1
            continue
        placed.append(k)
    by_type: dict[str, list[str]] = defaultdict(list)
    for k in placed:
        if k.text not in by_type[k.entity_type]:
            by_type[k.entity_type].append(k.text)
    report.kept_by_type = dict(sorted(by_type.items()))
    # persons: the surrogates of replaced PERSON spans, from stage 1 and stage 2
    surrogates = {
        bare_surrogate(sp, s)
        for sp, s in [*result.replacements, *result.post_replacements]
        if sp.entity_type == "PERSON"
    }
    if surrogates and placed:
        for a, b in _paragraphs(out):
            para = out[a:b]
            here = [s for s in sorted(surrogates) if _find(s, para)]
            if not here:
                continue
            details = [(k.entity_type, k.text) for k in placed if _find(k.text, para)]
            for s in here:
                for d in details:
                    if d not in report.per_person.setdefault(s, []):
                        report.per_person[s].append(d)
    if probe is not None:
        failure = None
        try:
            reply = probe(PROBE_SYSTEM, PROBE_USER.format(text=out), PROBE_SCHEMA)
        except (
            Exception
        ) as e:  # whatever the backend raised: its message may quote the text
            failure = f"{name}: the probe call failed ({type(e).__name__})"
        if (
            failure
        ):  # raised outside the except block, so nothing rides along as context
            raise DeidentificationError(failure)
        report.guesses, readable = _parse(reply)
        report.probe_unparsed = not readable
        report.probe = name
    return report


def local_probe(
    model: str = DEFAULT_LOCAL_MODEL,
    *,
    url: str | None = None,
    allow_remote: bool = False,
) -> Complete:
    """A probe on a local Ollama model: the text stays on this machine. A server elsewhere
    is refused here, when the probe is made, unless *allow_remote* (then the pseudonymised
    text travels there)."""
    import os

    base = url or os.environ.get("OLLAMA_HOST") or DEFAULT_OLLAMA_URL
    if not base.startswith("http"):
        base = "http://" + base
    if not allow_remote and not is_loopback(base):
        raise DeidentificationError(
            f"the probe's Ollama server {base!r} is not on this machine; "
            "pass allow_remote=True to send the text there"
        )
    return ollama_complete(model, url=url, allow_remote=allow_remote)
