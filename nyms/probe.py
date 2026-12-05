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

>>> from nyms import Pseudonymiser, Policy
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
from nyms.model_detect import DEFAULT_LOCAL_MODEL, Complete, ollama_complete
from nyms.taxonomy import ENTITY_TYPES, QUASI

#: Types whose kept spans count as quasi-identifiers (the taxonomy's quasi class, and
#: amounts and organisations, which narrow a person down as well).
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

    def to_dict(self) -> dict:
        return {
            "kept_by_type": self.kept_by_type,
            "per_person": {k: [list(x) for x in v] for k, v in self.per_person.items()},
            "guesses": [vars(g) for g in self.guesses],
            "probe": self.probe,
        }


def _is_quasi(entity_type: str) -> bool:
    t = ENTITY_TYPES.get(entity_type)
    return entity_type in EXTRA_QUASI_TYPES or (t is not None and t.identifier_class == QUASI)


def _paragraphs(text: str):
    for m in re.finditer(r"\S(?:.|\n(?!\s*\n))*", text):
        yield m.start(), m.end()


def parse_guesses(reply: str) -> list[Guess]:
    """The guesses in a probe reply; a reply that is not the expected JSON gives none."""
    try:
        data = json.loads(reply)
    except (TypeError, ValueError):
        m = re.search(r"\{.*\}", reply or "", re.S)
        try:
            data = json.loads(m.group(0)) if m else {}
        except ValueError:
            data = {}
    out = []
    for g in (data.get("guesses") if isinstance(data, dict) else None) or []:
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
    return out


def qi_report(result, *, probe: Complete | None = None, name: str = "probe") -> QiReport:
    """The quasi-identifiers *result* kept, and with a *probe* what a model infers from them.

    Per person means: the kept quasi-identifiers in the paragraphs where the person's
    surrogate appears (a text does not say which detail belongs to whom; proximity does).
    The probe is given ``result.text``, the pseudonymised text, never the original. A probe
    failure raises :class:`~nyms.errors.DeidentificationError` naming no text.
    """
    report = QiReport()
    by_type: dict[str, list[str]] = defaultdict(list)
    for k in result.kept:
        if _is_quasi(k.entity_type) and k.text not in by_type[k.entity_type]:
            by_type[k.entity_type].append(k.text)
    report.kept_by_type = dict(sorted(by_type.items()))
    # persons are the surrogates of replaced PERSON spans, found in the output text
    surrogates = {s for sp, s in result.replacements if sp.entity_type == "PERSON"}
    if surrogates and result.kept:
        text = result.text
        for a, b in _paragraphs(text):
            para = text[a:b]
            here = [s for s in sorted(surrogates) if s in para]
            if not here:
                continue
            qis = [
                (k.entity_type, k.text)
                for k in result.kept
                if _is_quasi(k.entity_type) and k.text in para
            ]
            for s in here:
                for q in qis:
                    if q not in report.per_person.setdefault(s, []):
                        report.per_person[s].append(q)
    if probe is not None:
        failure = None
        try:
            reply = probe(PROBE_SYSTEM, PROBE_USER.format(text=result.text), PROBE_SCHEMA)
        except DeidentificationError as e:
            failure = str(e)
        except Exception as e:  # the backend's failure, whatever its type
            failure = f"{name}: the probe call failed ({type(e).__name__})"
        if failure:  # raised outside the except block: nothing quoting the text rides along
            raise DeidentificationError(failure)
        report.guesses = parse_guesses(reply)
        report.probe = name
    return report


def local_probe(
    model: str = DEFAULT_LOCAL_MODEL, *, url: str | None = None, allow_remote: bool = False
) -> Complete:
    """A probe on a local Ollama model: the text stays on this machine (a server elsewhere is
    refused unless *allow_remote*)."""
    return ollama_complete(model, url=url, allow_remote=allow_remote)
