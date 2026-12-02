"""Model-based detectors: a language model decides what is sensitive, at the detectors seam.

Every detector here is an ordinary detector (a callable ``text -> list[Span]``), so it goes
wherever a regex detector goes: alone, as ``Pseudonymiser(detectors=[...])``, or after the
deterministic pass, as ``Pseudonymiser(post_detectors=[...])``, where it reads text whose
obvious identifiers are already surrogates, so the model never sees what the first pass caught.
:mod:`nyms.detection` names the useful combinations.

Three model families, one shape each:

- :class:`ModelDetector` with a **generative** backend: the model returns the sensitive
  substrings and their types as JSON; nyms finds them in the text itself (models are
  unreliable with character offsets, exact at copying). Backends are plain callables
  ``(system, user, schema) -> str``:

  - :func:`claude_complete`: Claude through the Claude Code CLI on the subscription
    (``claude -p``, through ``aix.claude_cli``; ``pip install "nyms[claude]"``). The text
    leaves the machine once, to Anthropic.
  - :func:`ollama_complete`: a local model through Ollama's ``/api/chat`` with the JSON
    schema as ``format`` (constrained decoding), stdlib only. Nothing leaves the machine.

- :class:`JevDetector`: Jev (TypeSafe's hosted decision model) writes no text, so it cannot
  extract spans; it judges candidates. A broad, cheap candidate generator (every span any
  deterministic detector finds at any score, every capitalised word sequence, every long
  number) proposes, one Choice question per candidate decides. Its recall is therefore
  bounded by the candidates.

Failures (unreachable backend, timeout, unparseable answer) raise
:class:`nyms.errors.DeidentificationError` and never return a partial result, because a
silent miss is a leak. Error messages never quote the text.

>>> fake = lambda system, user, schema: '{"entities": [{"text": "Ada Byron", "type": "PERSON"}]}'
>>> [(s.text, s.entity_type) for s in ModelDetector(fake)("Mail from Ada Byron today.")]
[('Ada Byron', 'PERSON')]
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field

from nyms.errors import DeidentificationError
from nyms.spans import Span

Complete = Callable[[str, str, dict], str]  # (system, user, json_schema) -> reply text

#: The types a model detector may report, with the definition the model is given. They are
#: taxonomy types (``nyms.taxonomy``), so the policy decides about them like any other span.
MODEL_TYPES: dict[str, str] = {
    "PERSON": "a person's name, full or partial (first name, surname, nickname, @handle)",
    "ORG": "the name of a company, organisation, school or institution",
    "EMAIL": "an e-mail address",
    "PHONE": "a telephone number",
    "ADDRESS": "a street address or a precise location of a person or a home",
    "ID_NUMBER": "an identifier of a person or an account: national ID, passport, customer, "
    "account, membership, policy, case or tax number",
    "IBAN": "a bank account or IBAN number",
    "CREDENTIAL": "a password, API key, token or secret",
    "AMOUNT": "a sum of money",
    "URL": "a web address that points at a person or a private resource",
    "DATE": "a date that is someone's birthday or another personal date",
}

DEFAULT_SCORE = 0.85  # strong (above WEAK_SCORE), below checksum-certain detectors
DEFAULT_MAX_CHARS = 6000  # one model call per chunk of about this many characters
DEFAULT_CLAUDE_MODEL = "haiku"
DEFAULT_LOCAL_MODEL = "qwen3.6:35b-a3b-coding"
DEFAULT_OLLAMA_URL = "http://localhost:11434"
DEFAULT_JEV_MODEL = "jev-1.14.0"
DEFAULT_JEV_URL = "https://api.typesafe.ai/v1/systemone"
JEV_KEY_ENV_VAR = "TYPESAFE_API_KEY"

SYSTEM_PROMPT = """You find sensitive information in text so it can be replaced before the text is shared.

Report every occurrence-worthy item of these kinds:
{types}

Rules:
- Copy each item EXACTLY as it appears in the text (same spelling, case, spacing and punctuation); never normalise or complete it.
- Report each distinct item once; one entry per item, not per occurrence.
- Do not report tokens that are already placeholders: anything like [PERSON_1], [EMAIL_2] or ##PERSON_3f9a1c2b7d##. But DO report any part of an item left next to a placeholder: a first name before a placeholder surname, a phone prefix, the rest of an address.
- Do not report common words, generic roles ("the landlord"), public products, programming terms or well-known public places unless they identify a private person.
- If nothing is sensitive, return an empty list.

Answer with JSON only: {{"entities": [{{"text": "...", "type": "..."}}]}}"""

USER_PROMPT = "Text:\n<<<\n{text}\n>>>"


def entity_schema(types: Iterable[str]) -> dict:
    """The JSON schema of a model detector's answer, for constrained decoding."""
    return {
        "type": "object",
        "properties": {
            "entities": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "text": {"type": "string"},
                        "type": {"type": "string", "enum": sorted(types)},
                    },
                    "required": ["text", "type"],
                },
            }
        },
        "required": ["entities"],
    }


# --------------------------------------------------------------------------- parsing, locating


def parse_entities(reply: str) -> list[dict]:
    """The ``entities`` list of a model's reply, tolerating code fences and prose around it.

    >>> parse_entities('Sure! ```json\\n{"entities": [{"text": "Bo", "type": "PERSON"}]}\\n```')
    [{'text': 'Bo', 'type': 'PERSON'}]
    """
    text = reply.strip()
    for candidate in (text, *_json_objects(text)):
        try:
            data = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(data, dict) and isinstance(data.get("entities"), list):
            return [
                e
                for e in data["entities"]
                if isinstance(e, dict) and isinstance(e.get("text"), str)
            ]
        if isinstance(data, list):
            return [e for e in data if isinstance(e, dict) and "text" in e]
    raise DeidentificationError("model reply is not the expected JSON")


def _json_objects(text: str) -> Iterator[str]:
    """Balanced ``{...}`` substrings, outermost first."""
    depth, start = 0, None
    for i, ch in enumerate(text):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
            if depth == 0 and start is not None:
                yield text[start : i + 1]


_PLACEHOLDER_RE = re.compile(r"^\s*(\[[^\]]*\]|##[^#]*##)\s*$")


def locate(
    text: str,
    entities: Iterable[dict],
    *,
    types: Iterable[str] = MODEL_TYPES,
    detector: str = "model",
    score: float = DEFAULT_SCORE,
    min_chars: int = 2,
) -> list[Span]:
    """Every occurrence in *text* of each reported entity, as spans.

    Exact match first, word-bounded when the item starts or ends with a word character; then
    the same, case-insensitive and whitespace-tolerant. An item found nowhere is dropped
    (a model's paraphrase cannot be replaced). Placeholders the model echoed are ignored.

    >>> [(s.start, s.text) for s in locate("Bo met bo and Bob.", [{"text": "Bo", "type": "PERSON"}])]
    [(0, 'Bo')]
    """
    allowed = set(types)
    out: list[Span] = []
    seen: set[tuple[int, int]] = set()
    for e in entities:
        value = str(e.get("text", "")).strip()
        etype = str(e.get("type", "")).strip().upper()
        if etype not in allowed or len(value) < min_chars:
            continue
        if _PLACEHOLDER_RE.match(value):
            continue
        for pattern in _patterns(value):
            hits = [(m.start(), m.end()) for m in pattern.finditer(text)]
            if hits:
                break
        for start, end in hits:
            if (start, end) in seen:
                continue
            seen.add((start, end))
            out.append(Span(start, end, etype, text[start:end], score, detector))
    return sorted(out, key=lambda s: (s.start, -s.end))


def _patterns(value: str) -> Iterator[re.Pattern]:
    body = r"\s+".join(re.escape(p) for p in value.split())
    left = r"(?<![\w])" if re.match(r"\w", value) else ""
    right = r"(?![\w])" if re.search(r"\w$", value) else ""
    yield re.compile(left + re.escape(value) + right)
    yield re.compile(left + body + right, re.IGNORECASE)


def chunks(text: str, max_chars: int = DEFAULT_MAX_CHARS) -> Iterator[tuple[int, str]]:
    """``(offset, piece)`` pieces of at most about *max_chars*, cut at blank lines, then lines.

    >>> [(o, len(p)) for o, p in chunks("a" * 5 + "\\n\\n" + "b" * 5, max_chars=6)]
    [(0, 6), (6, 6)]
    """
    if len(text) <= max_chars:
        yield 0, text
        return
    start = 0
    while start < len(text):
        end = min(len(text), start + max_chars)
        if end < len(text):
            cut = max(text.rfind("\n\n", start, end), text.rfind("\n", start, end))
            if cut > start:
                end = cut + 1
        yield start, text[start:end]
        start = end


# --------------------------------------------------------------------------- the detector


@dataclass
class ModelDetector:
    """A generative model as a detector: ``text -> spans``. See the module docstring.

    *complete* is the backend, ``(system, user, schema) -> reply``. The text is cut into
    chunks of about *max_chars*, one call each.
    """

    complete: Complete
    name: str = "model"
    types: Sequence[str] = tuple(MODEL_TYPES)
    max_chars: int = DEFAULT_MAX_CHARS
    score: float = DEFAULT_SCORE
    system_prompt: str = SYSTEM_PROMPT
    user_prompt: str = USER_PROMPT
    #: chunks sent at once (a hosted model: 4 is reasonable; a local one: 1)
    workers: int = 1
    entity_type: str | None = None  # a model detector emits several types

    def __call__(self, text: str) -> list[Span]:
        if not text.strip():
            return []
        system = self.system_prompt.format(
            types="\n".join(f"- {t}: {MODEL_TYPES.get(t, t)}" for t in self.types)
        )
        schema = entity_schema(self.types)

        def ask(piece: str) -> str:
            try:
                return self.complete(system, self.user_prompt.format(text=piece), schema)
            except DeidentificationError:
                raise
            except Exception as e:  # the backend's own failure, whatever its type
                raise DeidentificationError(
                    f"{self.name}: the model call failed ({type(e).__name__})"
                ) from None

        pieces = [(o, p) for o, p in chunks(text, self.max_chars) if p.strip()]
        if self.workers > 1 and len(pieces) > 1:
            from concurrent.futures import ThreadPoolExecutor

            with ThreadPoolExecutor(min(self.workers, len(pieces))) as ex:
                replies = list(ex.map(lambda op: ask(op[1]), pieces))
        else:
            replies = [ask(p) for _, p in pieces]
        out: list[Span] = []
        for (offset, piece), reply in zip(pieces, replies):
            entities = parse_entities(reply)
            out.extend(
                Span(
                    s.start + offset,
                    s.end + offset,
                    s.entity_type,
                    s.text,
                    s.score,
                    s.detector,
                )
                for s in locate(
                    piece,
                    entities,
                    types=self.types,
                    detector=self.name,
                    score=self.score,
                )
            )
        return out


# --------------------------------------------------------------------------- backends


def claude_complete(
    model: str = DEFAULT_CLAUDE_MODEL, *, timeout: float = 300, runner=None
) -> Complete:
    """Claude through the Claude Code CLI on the subscription (``claude -p``), via ``aix``.

    The call is isolated by ``aix.claude_cli`` (no API key in the child, no tools, no
    session kept, a fresh empty working folder). Needs ``pip install "nyms[claude]"`` and a
    logged-in ``claude`` CLI.
    """
    try:
        from aix.claude_cli import claude_cli_complete
    except ImportError:
        raise DeidentificationError(
            'the Claude detector needs aix: pip install "nyms[claude]"'
        ) from None

    def complete(system: str, user: str, schema: dict) -> str:
        c = claude_cli_complete(
            [{"role": "system", "content": system}, {"role": "user", "content": user}],
            model=f"claude-cli/{model}",
            timeout=timeout,
            runner=runner,
        )
        return c.texts[0]

    complete.__name__ = f"claude_{model}"
    return complete


def _post_json(
    url: str, payload: dict, *, headers: dict | None = None, timeout: float, opener=None
) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST",
    )
    try:
        with (opener or urllib.request.urlopen)(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise DeidentificationError(f"{url}: HTTP {e.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise DeidentificationError(f"{url}: unreachable ({type(e).__name__})") from None


def ollama_complete(
    model: str = DEFAULT_LOCAL_MODEL,
    *,
    url: str | None = None,
    timeout: float = 600,
    temperature: float = 0.0,
    num_ctx: int = 16384,
    opener=None,
) -> Complete:
    """A local model through Ollama's ``/api/chat``, the schema as ``format``. Stdlib only.

    *url* defaults to ``$OLLAMA_HOST`` or ``http://localhost:11434``. Thinking is turned off
    (the schema-constrained answer is all that is wanted).
    """
    base = (url or os.environ.get("OLLAMA_HOST") or DEFAULT_OLLAMA_URL).rstrip("/")
    if not base.startswith("http"):
        base = "http://" + base

    def complete(system: str, user: str, schema: dict) -> str:
        data = _post_json(
            f"{base}/api/chat",
            {
                "model": model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "format": schema,
                "stream": False,
                "think": False,
                "options": {"temperature": temperature, "num_ctx": num_ctx},
            },
            timeout=timeout,
            opener=opener,
        )
        return str((data.get("message") or {}).get("content", ""))

    complete.__name__ = f"ollama_{model}"
    return complete


def claude_detector(model: str = DEFAULT_CLAUDE_MODEL, **kw) -> ModelDetector:
    """A :class:`ModelDetector` on Claude through the subscription."""
    kw.setdefault("workers", 4)
    return ModelDetector(claude_complete(model), name=f"claude:{model}", **kw)


def local_detector(model: str = DEFAULT_LOCAL_MODEL, *, url=None, **kw) -> ModelDetector:
    """A :class:`ModelDetector` on a local Ollama model."""
    return ModelDetector(ollama_complete(model, url=url), name=f"local:{model}", **kw)


# --------------------------------------------------------------------------- Jev

_CAPITALISED_RE = re.compile(
    r"(?<![\w@#])[A-ZÀ-ÖØ-Þ][\w'’\-]*(?:[ \t]+(?:(?:de|van|von|da|di|le|la|du|af)[ \t]+)?"
    r"[A-ZÀ-ÖØ-Þ][\w'’\-]*)*"
)
_HANDLE_RE = re.compile(r"(?<![\w])@[\w.\-]{2,}")
_LONG_NUMBER_RE = re.compile(r"(?<![\w])\+?\d[\d \-./]{4,}\d(?![\w])")


def candidate_spans(text: str, *, detectors=None) -> list[Span]:
    """Broad, cheap candidates for a judging model: every deterministic span at any score,
    every capitalised word sequence, every @handle and every long number. Placeholders are
    never candidates."""
    from nyms.detect import default_detectors, detect_raw, HASH_TOKEN_RE

    shielded = [
        (m.start(), m.end())
        for m in re.finditer(r"\[[A-Z][^\]\n]{0,40}\]|" + HASH_TOKEN_RE.pattern, text)
    ]

    def free(a: int, b: int) -> bool:
        return not any(s < b and a < e for s, e in shielded)

    out: dict[tuple[int, int], Span] = {}
    for s in detect_raw(text, default_detectors() if detectors is None else detectors):
        if free(s.start, s.end):
            out.setdefault((s.start, s.end), s)
    for rx, etype in (
        (_CAPITALISED_RE, "PERSON"),
        (_HANDLE_RE, "PERSON"),
        (_LONG_NUMBER_RE, "ID_NUMBER"),
    ):
        for m in rx.finditer(text):
            if free(m.start(), m.end()) and len(m.group(0)) >= 2:
                out.setdefault(
                    (m.start(), m.end()),
                    Span(m.start(), m.end(), etype, m.group(0), 0.3, "candidate"),
                )
    return sorted(out.values(), key=lambda s: (s.start, -s.end))


def jev_post(
    *, url: str = DEFAULT_JEV_URL, key: str | None = None, timeout: float = 60, opener=None
) -> Callable[[dict], dict]:
    """A Jev request function ``payload -> response``; the key from ``$TYPESAFE_API_KEY``."""

    def post(payload: dict) -> dict:
        k = key or os.environ.get(JEV_KEY_ENV_VAR)
        if not k:
            raise DeidentificationError(f"Jev needs ${JEV_KEY_ENV_VAR}")
        return _post_json(
            url,
            payload,
            headers={"Authorization": f"Bearer {k}"},
            timeout=timeout,
            opener=opener,
        )

    return post


@dataclass
class JevDetector:
    """Jev judges candidate spans: one Choice question per candidate, in batches.

    A candidate is replaced when Jev's choice is a sensitive type with probability at least
    *threshold* summed over the sensitive options (that is, ``1 - P(none)``).
    """

    post: Callable[[dict], dict] = field(default_factory=jev_post)
    model: str = DEFAULT_JEV_MODEL
    name: str = "jev"
    types: Sequence[str] = ("PERSON", "ORG", "EMAIL", "PHONE", "ADDRESS", "ID_NUMBER",
                            "IBAN", "CREDENTIAL", "AMOUNT")  # fmt: skip
    threshold: float = 0.5
    batch: int = 48
    max_chars: int = DEFAULT_MAX_CHARS
    context_chars: int = 60
    score: float = DEFAULT_SCORE
    candidates: Callable[[str], list[Span]] = candidate_spans

    def _criteria(self) -> dict:
        crit = {t.lower(): MODEL_TYPES.get(t, t) for t in self.types}
        crit["none"] = (
            "not sensitive: an ordinary word, a generic role, a public product, "
            "a programming term, a well-known public place or organisation"
        )
        return crit

    def __call__(self, text: str) -> list[Span]:
        out: list[Span] = []
        for offset, piece in chunks(text, self.max_chars):
            cands = self.candidates(piece)
            for i in range(0, len(cands), self.batch):
                out.extend(
                    Span(s.start + offset, s.end + offset, s.entity_type, s.text,
                         s.score, s.detector)  # fmt: skip
                    for s in self._judge(piece, cands[i : i + self.batch])
                )
        return out

    def _judge(self, text: str, cands: list[Span]) -> list[Span]:
        if not cands:
            return []
        crit = self._criteria()
        questions = {}
        for j, c in enumerate(cands):
            before = text[max(0, c.start - self.context_chars) : c.start]
            after = text[c.end : c.end + self.context_chars]
            questions[f"q{j}"] = {
                "type": "choice",
                "instructions": (
                    "Should the marked span be hidden before this text is shared with an AI? "
                    "If so, what kind of sensitive information is it? "
                    f"Context: …{before}⟦{c.text}⟧{after}… Marked span: ⟦{c.text}⟧"
                ),
                "criteria": crit,
            }
        try:
            resp = self.post(
                {"model": self.model, "state": text, "questions": questions}
            )
        except DeidentificationError:
            raise
        except Exception as e:
            raise DeidentificationError(f"jev: request failed ({type(e).__name__})") from None
        answers = resp.get("answers") or {}
        out = []
        for j, c in enumerate(cands):
            a = answers.get(f"q{j}") or {}
            probs = a.get("probabilities") or {}
            choice = str(a.get("choice", "none")).lower()
            p_none = float(probs.get("none", 1.0 if choice == "none" else 0.0))
            if 1.0 - p_none < self.threshold or choice == "none":
                continue
            etype = choice.upper() if choice.upper() in self.types else c.entity_type
            out.append(Span(c.start, c.end, etype, c.text, self.score, self.name))
        return out
