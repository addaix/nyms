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
  number, every whole street address) proposes, one Choice question per candidate decides.
  Its recall is therefore bounded by the candidates.

Failures (unreachable backend, timeout, unparseable answer) raise
:class:`nyms.errors.DeidentificationError` and never return a partial result, because a
silent miss is a leak. Error messages never quote the text.

>>> fake = lambda system, user, schema: '{"entities": [{"text": "Ada Byron", "type": "PERSON"}]}'
>>> [(s.text, s.entity_type) for s in ModelDetector(fake)("Mail from Ada Byron today.")]
[('Ada Byron', 'PERSON')]
"""

from __future__ import annotations

from typing import ClassVar

import json
import os
import re
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field

from nyms.addresses import CANDIDATE_SCORE, address_candidates
from nyms.errors import DeidentificationError
from nyms.spans import Span
from nyms.taxonomy import ENTITY_TYPES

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

#: The types whose aliases (``taxonomy``: "NAME", "EMAIL_ADDRESS") a model may use for them:
#: those every preset policy replaces.
ALIASED_TYPES = (
    "PERSON",
    "EMAIL",
    "PHONE",
    "ADDRESS",
    "IBAN",
    "CREDENTIAL",
    "ID_NUMBER",
)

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
    An entry that cannot be read raises.

    >>> parse_entities('Sure! ```json\\n{"entities": [{"text": "Bo", "type": "PERSON"}]}\\n```')
    [{'text': 'Bo', 'type': 'PERSON'}]
    """
    text = reply.strip()
    for candidate in (text, *_json_objects(text)):
        try:
            data = json.loads(candidate)
        except ValueError:
            continue
        entities = data.get("entities") if isinstance(data, dict) else data
        if isinstance(entities, list):
            named = [e for e in entities if not _names_nothing(e)]
            if not all(map(_is_item, named)):
                raise DeidentificationError(
                    "a model reported an item that is not an object with a 'text'"
                )
            return named
    raise DeidentificationError("model reply is not the expected JSON")


def _names_nothing(entry) -> bool:
    """``null``, or an object with no text and no other words: skipping it loses nothing."""
    if entry is None:
        return True
    if not isinstance(entry, dict) or not _is_blank(entry.get("text")):
        return False
    about = ("text", "type", "score", "confidence", "start", "end")
    return all(_is_blank(v) for k, v in entry.items() if k not in about)


def _is_blank(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _is_item(entry) -> bool:
    """An object whose ``text`` is words, or a number the model left unquoted."""
    value = entry.get("text") if isinstance(entry, dict) else None
    return (
        isinstance(value, (str, int, float))
        and not isinstance(value, bool)
        and not _is_blank(value)
    )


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


def _type_name(name) -> str:
    """How type names are compared: ``"person name"`` and ``"PERSON_NAME"`` are one."""
    return "_".join(str(name).upper().split())


def _aliases(types: Iterable[str]) -> dict[str, str]:
    """``{alias: type}`` of the :data:`ALIASED_TYPES` in *types*, without an alias that two
    types share ("LOCATION": an address or a town)."""
    owners: dict[str, list[str]] = {}
    for et in ENTITY_TYPES.values():
        for alias in et.aliases:
            owners.setdefault(alias, []).append(et.name)
    usable = set(types) & set(ALIASED_TYPES)
    return {a: o[0] for a, o in owners.items() if len(o) == 1 and o[0] in usable}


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
    An item under a type outside *types* is never skipped in silence. An alias of a listed
    type among :data:`ALIASED_TYPES` is that type; any other raises, unless names (PERSON)
    cover it, and so does an alias whose place a listed type of another kind takes.
    Guessing a type for it would be worse: what is stored under a wrong type can take the
    place of a name in the texts that follow.

    >>> [(s.start, s.text) for s in locate("Bo met bo and Bob.", [{"text": "Bo", "type": "PERSON"}])]
    [(0, 'Bo')]
    >>> [s.entity_type for s in locate("Bo left.", [{"text": "Bo", "type": "Name"}])]
    ['PERSON']
    """
    allowed = tuple(types)
    names = _aliases(allowed) | {_type_name(t): t for t in allowed}
    out: list[Span] = []
    seen: dict[tuple[int, int], str] = {}
    unlisted: list[tuple[int, int]] = []

    def is_alias(e: dict) -> bool:
        name = _type_name(e.get("type", ""))
        return name != _type_name(names.get(name, name))

    for e in sorted(entities, key=is_alias):  # an item's own type before an alias
        reported = e.get("text", "")
        value = str(reported).strip()
        etype = names.get(_type_name(e.get("type", "")))
        if len(value) < min_chars or _PLACEHOLDER_RE.match(value):
            continue
        for pattern in _patterns(value):
            hits = [(m.start(), m.end()) for m in pattern.finditer(text)]
            if hits:
                break
        if not hits and not isinstance(reported, str):
            raise DeidentificationError(
                "a model reported a number without its quotes, and it is not in the text "
                "as such"
            )
        if etype is None:
            unlisted += hits
            continue
        for start, end in hits:
            if (start, end) in seen:
                if is_alias(e) and seen[start, end] != etype:
                    unlisted.append((start, end))
                continue
            seen[start, end] = etype
            out.append(Span(start, end, etype, text[start:end], score, detector))
    # only names cover: every policy preset replaces them
    covers = [(s.start, s.end) for s in out if s.entity_type == "PERSON"]
    if any(not any(a <= x and y <= b for a, b in covers) for x, y in unlisted):
        raise DeidentificationError(
            "a model reported an item under a type outside its list "
            f"({', '.join(sorted(allowed))}), so the text is not safe to send"
        )
    return sorted(out, key=lambda s: (s.start, -s.end))


def _patterns(value: str) -> Iterator[re.Pattern]:
    body = r"\s+".join(re.escape(p) for p in value.split())
    left = r"(?<![\w])" if re.match(r"\w", value) else ""
    right = r"(?![\w])" if re.search(r"\w$", value) else ""
    yield re.compile(left + re.escape(value) + right)
    yield re.compile(left + body + right, re.IGNORECASE)


def chunks(
    text: str, max_chars: int = DEFAULT_MAX_CHARS, *, overlap: int = 200
) -> Iterator[tuple[int, str]]:
    """``(offset, piece)`` pieces of at most about *max_chars*, cut at a blank line, else a
    line, else whitespace, and overlapping the previous piece by about *overlap* characters
    (so a name across a cut is whole in one of them; the caller dedupes spans).

    >>> [(o, len(p)) for o, p in chunks("a" * 5 + "\\n\\n" + "b" * 5, max_chars=6, overlap=0)]
    [(0, 6), (6, 6)]
    >>> [p for _, p in chunks("alpha beta gamma delta", max_chars=12, overlap=6)]
    ['alpha beta ', 'beta gamma ', 'gamma delta']
    """
    if len(text) <= max_chars:
        yield 0, text
        return
    start = 0
    while start < len(text):
        end = min(len(text), start + max_chars)
        if end < len(text):
            floor = start + max_chars // 2
            cut = max(text.rfind("\n\n", floor, end), text.rfind("\n", floor, end))
            if cut < floor:
                cut = max(text.rfind(" ", floor, end), text.rfind("\t", floor, end))
            if cut >= floor:
                end = cut + 1
        yield start, text[start:end]
        if end >= len(text):
            return
        nxt = end - overlap
        if overlap and nxt > start:
            ws = text.rfind(" ", start, nxt + 1)  # back to the start of a word
            nxt = ws + 1 if ws > start else nxt
        start = max(nxt, start + 1)


# --------------------------------------------------------------------------- the detector


@dataclass
class ModelDetector:
    """A generative model as a detector: ``text -> spans``. See the module docstring.

    *complete* is the backend, ``(system, user, schema) -> reply``. The text is cut into
    chunks of about *max_chars*, one call each.
    """

    complete: Complete
    name: str = "model"
    is_model: ClassVar[bool] = True
    types: Sequence[str] = tuple(MODEL_TYPES)
    max_chars: int = DEFAULT_MAX_CHARS
    score: float = DEFAULT_SCORE
    system_prompt: str = SYSTEM_PROMPT
    user_prompt: str = USER_PROMPT
    #: chunks sent at once (a hosted model: 4 is reasonable; a local one: 1)
    workers: int = 1
    entity_type: str | None = None  # a model detector emits several types

    def __post_init__(self) -> None:
        self.types = tuple(self.types)  # read at each call: an iterator would run dry

    def __call__(self, text: str) -> list[Span]:
        if not text.strip():
            return []
        system = self.system_prompt.format(
            types="\n".join(f"- {t}: {MODEL_TYPES.get(t, t)}" for t in self.types)
        )
        schema = entity_schema(self.types)

        def ask(piece: str) -> str:
            failure = None
            try:
                return self.complete(
                    system, self.user_prompt.format(text=piece), schema
                )
            except DeidentificationError as e:
                failure = str(e)
            except Exception as e:  # the backend's own failure, whatever its type
                failure = f"{self.name}: the model call failed ({type(e).__name__})"
            # raised outside the except block, so no backend message (which may quote the
            # text) rides along as the exception's context
            raise DeidentificationError(failure)

        pieces = [(o, p) for o, p in chunks(text, self.max_chars) if p.strip()]
        if self.workers > 1 and len(pieces) > 1:
            from concurrent.futures import ThreadPoolExecutor

            with ThreadPoolExecutor(min(self.workers, len(pieces))) as ex:
                replies = list(ex.map(lambda op: ask(op[1]), pieces))
        else:
            replies = [ask(p) for _, p in pieces]
        out: list[Span] = []
        seen: set[tuple[int, int]] = set()
        for (offset, piece), reply in zip(pieces, replies):
            entities = parse_entities(reply)
            for sp in locate(
                piece, entities, types=self.types, detector=self.name, score=self.score
            ):
                key = (sp.start + offset, sp.end + offset)
                if key not in seen:  # overlapping chunks report a span twice
                    seen.add(key)
                    out.append(
                        Span(*key, sp.entity_type, sp.text, sp.score, sp.detector)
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

    def complete(system: str, user: str, schema: dict) -> str:
        try:  # imported at call time: building the detector never needs aix
            from aix.claude_cli import claude_cli_complete
        except ImportError:
            claude_cli_complete = None
        if claude_cli_complete is None:
            raise DeidentificationError(
                'the Claude detector needs aix: pip install "nyms[claude]"'
            )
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
        failure = f"{url}: HTTP {e.code}"
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        failure = f"{url}: unreachable ({type(e).__name__})"
    except ValueError:
        failure = f"{url}: the answer is not JSON"
    raise DeidentificationError(failure)


def is_loopback(url: str) -> bool:
    """Whether *url* names this machine.

    >>> is_loopback("http://localhost:11434"), is_loopback("http://10.0.0.5:11434")
    (True, False)
    """
    import ipaddress
    from urllib.parse import urlsplit

    host = (urlsplit(url).hostname or "").strip("[]")
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def ollama_complete(
    model: str = DEFAULT_LOCAL_MODEL,
    *,
    url: str | None = None,
    timeout: float = 600,
    temperature: float = 0.0,
    num_ctx: int = 16384,
    allow_remote: bool = False,
    opener=None,
) -> Complete:
    """A local model through Ollama's ``/api/chat``, the schema as ``format``. Stdlib only.

    *url* defaults to ``$OLLAMA_HOST`` or ``http://localhost:11434``. Thinking is turned off
    (the schema-constrained answer is all that is wanted). The point of this backend is that
    the text stays on this machine, so a server elsewhere is refused unless *allow_remote*
    (then the original text travels to that host, over plain HTTP unless the URL is https).
    """
    base = (url or os.environ.get("OLLAMA_HOST") or DEFAULT_OLLAMA_URL).rstrip("/")
    if not base.startswith("http"):
        base = "http://" + base

    def complete(system: str, user: str, schema: dict) -> str:
        if not allow_remote and not is_loopback(base):
            raise DeidentificationError(
                f"the local detector's Ollama server {base!r} is not on this machine; "
                "pass allow_remote=True to send text there"
            )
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


def local_detector(
    model: str = DEFAULT_LOCAL_MODEL, *, url=None, allow_remote: bool = False, **kw
) -> ModelDetector:
    """A :class:`ModelDetector` on a local Ollama model."""
    return ModelDetector(
        ollama_complete(model, url=url, allow_remote=allow_remote),
        name=f"local:{model}",
        **kw,
    )


# --------------------------------------------------------------------------- Jev

_CAPITALISED_RE = re.compile(
    r"(?<![\w@#])[A-ZÀ-ÖØ-Þ][\w'’\-]*(?:[ \t]+(?:(?:de|van|von|da|di|le|la|du|af)[ \t]+)?"
    r"[A-ZÀ-ÖØ-Þ][\w'’\-]*)*"
)
_HANDLE_RE = re.compile(r"(?<![\w])@[\w.\-]{2,}")
_LONG_NUMBER_RE = re.compile(r"(?<![\w])\+?\d[\d \-./]{4,}\d(?![\w])")


def _regex_generator(rx: re.Pattern, etype: str):
    def generate(text: str) -> list[Span]:
        return [
            Span(m.start(), m.end(), etype, m.group(0), CANDIDATE_SCORE, "candidate")
            for m in rx.finditer(text)
            if len(m.group(0)) >= 2
        ]

    return generate


def address_generator(text: str) -> list[Span]:
    """Whole street addresses, as :func:`nyms.addresses.address_candidates` forms them."""
    return address_candidates(text)


#: The candidate generators every judge starts from: ``text -> list[Span]``, each proposing
#: spans of one shape (capitalised sequences, handles, long numbers).
BASE_GENERATORS: tuple[Callable[[str], list[Span]], ...] = (
    _regex_generator(_CAPITALISED_RE, "PERSON"),
    _regex_generator(_HANDLE_RE, "PERSON"),
    _regex_generator(_LONG_NUMBER_RE, "ID_NUMBER"),
)
#: The default set: the base ones and the whole-address generator.
DEFAULT_GENERATORS = (*BASE_GENERATORS, address_generator)


def candidate_spans(
    text: str,
    *,
    detectors=None,
    token_re: re.Pattern | None = None,
    generators: Sequence[Callable[[str], list[Span]]] = DEFAULT_GENERATORS,
) -> list[Span]:
    """Broad, cheap candidates for a judging model: every deterministic span at any score,
    then what each of *generators* proposes (by default every capitalised word sequence,
    every @handle, every long number and every whole street address). Placeholders are
    never candidates. *token_re* is the shape of the strategy's tokens (``strategy.token_re``)."""
    from nyms.detect import HASH_TOKEN_RE, default_detectors, detect_raw

    shapes = [HASH_TOKEN_RE.pattern] + ([token_re.pattern] if token_re else [])

    shielded = [
        (m.start(), m.end())
        for m in re.finditer("|".join([r"\[[A-Z][^\]\n]{0,40}\]", *shapes]), text)
    ]

    def free(a: int, b: int) -> bool:
        return not any(s < b and a < e for s, e in shielded)

    out: dict[tuple[int, int], Span] = {}
    for s in detect_raw(text, default_detectors() if detectors is None else detectors):
        if free(s.start, s.end):
            out.setdefault((s.start, s.end), s)
    for generate in tuple(generators):
        for s in generate(text):
            if free(s.start, s.end):
                out.setdefault((s.start, s.end), s)
    return sorted(out.values(), key=lambda s: (s.start, -s.end))


def jev_post(
    *,
    url: str = DEFAULT_JEV_URL,
    key: str | None = None,
    timeout: float = 60,
    opener=None,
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
    is_model: ClassVar[bool] = True
    types: Sequence[str] = ("PERSON", "ORG", "EMAIL", "PHONE", "ADDRESS", "ID_NUMBER",
                            "IBAN", "CREDENTIAL", "AMOUNT")  # fmt: skip
    threshold: float = 0.5
    batch: int = 48
    max_chars: int = DEFAULT_MAX_CHARS
    context_chars: int = 60
    score: float = DEFAULT_SCORE
    candidates: Callable[[str], list[Span]] | None = None
    #: the generators :func:`candidate_spans` runs when *candidates* is not given
    generators: Sequence[Callable[[str], list[Span]]] = DEFAULT_GENERATORS
    #: the shape of the pseudonymiser's tokens, which are never candidates; a
    #: :class:`nyms.core.Pseudonymiser` binds its strategy's shape here when left ``None``
    token_re: re.Pattern | None = None

    def __post_init__(self) -> None:
        self.generators = tuple(self.generators)  # a one-shot iterator would run dry

    def _criteria(self) -> dict:
        crit = {t.lower(): MODEL_TYPES.get(t, t) for t in self.types}
        crit["none"] = (
            "not sensitive: an ordinary word, a generic role, a public product, "
            "a programming term, a well-known public place or organisation"
        )
        return crit

    def __call__(self, text: str) -> list[Span]:
        out: dict[tuple[int, int], Span] = {}
        for offset, piece in chunks(text, self.max_chars):
            cands = (
                self.candidates(piece)
                if self.candidates is not None
                else candidate_spans(
                    piece, token_re=self.token_re, generators=self.generators
                )
            )
            for i in range(0, len(cands), self.batch):
                for s in self._judge(piece, cands[i : i + self.batch]):
                    key = (s.start + offset, s.end + offset)
                    out.setdefault(
                        key, Span(*key, s.entity_type, s.text, s.score, s.detector)
                    )
        return sorted(out.values(), key=lambda s: (s.start, -s.end))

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
        failure = None
        try:
            resp = self.post(
                {"model": self.model, "state": text, "questions": questions}
            )
        except DeidentificationError as e:
            failure = str(e)
        except Exception as e:
            failure = f"jev: request failed ({type(e).__name__})"
        if failure:
            raise DeidentificationError(failure)
        answers = resp.get("answers") if isinstance(resp, dict) else None
        if not isinstance(answers, dict) or any(
            not isinstance(answers.get(f"q{j}"), dict)
            or "choice" not in answers[f"q{j}"]
            for j in range(len(cands))
        ):  # an error body, a rate limit or a partial answer is a failure, never "none"
            raise DeidentificationError(
                "jev: the answer lacks a choice for some candidates"
            )
        out = []
        for j, c in enumerate(cands):
            a = answers[f"q{j}"]
            probs = a.get("probabilities") or {}
            choice = str(a["choice"]).lower()
            p_none = float(probs.get("none", 1.0 if choice == "none" else 0.0))
            if 1.0 - p_none < self.threshold or choice == "none":
                continue
            etype = choice.upper() if choice.upper() in self.types else c.entity_type
            out.append(Span(c.start, c.end, etype, c.text, self.score, self.name))
        return out
