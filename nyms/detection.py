"""Named detection set-ups: which detectors run first, which run on the pseudonymised text.

The detector seam has two slots on :class:`nyms.Pseudonymiser`: ``detectors`` (stage 1, on
the original text) and ``post_detectors`` (stage 2, on the text stage 1 already
pseudonymised, so a model there never sees what stage 1 caught). A **detection** is a name
for a filled pair, ``"<stage 1>[+<stage 2>...]"``:

==========================  ==========================================  =========================
detection                   stage 1 (sees the original)                 stage 2 (sees surrogates)
==========================  ==========================================  =========================
``deterministic``           regex, checksum, gazetteer (no model)       none
``claude``                  Claude via the subscription                 none
``local``                   a local Ollama model                        none
``gliner``                  a GLiNER span model on this machine         none
``jev``                     Jev judging broad candidates                none
``deterministic+claude``    regex, checksum, gazetteer                  Claude
``deterministic+local``     regex, checksum, gazetteer                  a local Ollama model
``deterministic+jev``       regex, checksum, gazetteer                  Jev
==========================  ==========================================  =========================

Any registered name may be chained (``deterministic+local+claude``). A new backend is one
entry in :data:`DETECTOR_FACTORIES`.

>>> first, then = detection_detectors("deterministic")
>>> len(first) > 10, then
(True, [])
>>> sorted(DETECTOR_FACTORIES)
['claude', 'deterministic', 'gliner', 'jev', 'local']
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from nyms.detect import default_detectors

DEFAULT_DETECTION = "deterministic"


def _deterministic(*, names: Iterable[str] = (), **_) -> list:
    return default_detectors(names=names)


def _claude(*, claude_model: str | None = None, **_) -> list:
    from nyms.model_detect import DEFAULT_CLAUDE_MODEL, claude_detector

    return [claude_detector(claude_model or DEFAULT_CLAUDE_MODEL)]


def _local(
    *, local_model: str | None = None, ollama_url: str | None = None, **_
) -> list:
    from nyms.model_detect import DEFAULT_LOCAL_MODEL, local_detector

    return [local_detector(local_model or DEFAULT_LOCAL_MODEL, url=ollama_url)]


def _jev(*, jev_model: str | None = None, **_) -> list:
    from nyms.model_detect import DEFAULT_JEV_MODEL, JevDetector

    return [JevDetector(model=jev_model or DEFAULT_JEV_MODEL)]


def _gliner(*, gliner_model: str | None = None, **_) -> list:
    from nyms.span_detect import DEFAULT_GLINER_MODEL, GlinerDetector

    return [GlinerDetector(model=gliner_model or DEFAULT_GLINER_MODEL)]


#: name -> factory(**options) -> list of detectors. Options: names, claude_model,
#: local_model, ollama_url, jev_model, gliner_model (each factory takes what it needs).
DETECTOR_FACTORIES: dict[str, Callable[..., list]] = {
    "deterministic": _deterministic,
    "claude": _claude,
    "local": _local,
    "jev": _jev,
    "gliner": _gliner,
}


def parse_detection(detection: str) -> list[str]:
    """``"deterministic+claude"`` -> ``["deterministic", "claude"]``, each name checked.

    >>> parse_detection(" deterministic + local ")
    ['deterministic', 'local']
    """
    parts = [
        p.strip() for p in (detection or DEFAULT_DETECTION).split("+") if p.strip()
    ]
    unknown = [p for p in parts if p not in DETECTOR_FACTORIES]
    if unknown or not parts:
        raise ValueError(
            f"unknown detection {detection!r}: use names from {sorted(DETECTOR_FACTORIES)} "
            "joined by '+', the first runs on the original text, the rest after it"
        )
    return parts


def detection_detectors(
    detection: str = DEFAULT_DETECTION, **options
) -> tuple[list, list]:
    """``(detectors, post_detectors)`` for a detection name. Model backends are built
    lazily here, but nothing is called until text is processed."""
    first, *rest = parse_detection(detection)
    post: list = []
    for name in rest:
        post.extend(DETECTOR_FACTORIES[name](**options))
    return DETECTOR_FACTORIES[first](**options), post
