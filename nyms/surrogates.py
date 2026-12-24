"""Surrogate (pseudonym) generation: what replaces a detected value.

A **surrogate strategy** is a callable ``(entity_type, value, *, vault) -> str`` that returns
the replacement for a value seen for the first time; the mapping store calls it once per new
value and remembers the answer, so every later occurrence gets the same surrogate. ``vault``
is the store itself, exposing ``__contains__`` (is this surrogate taken?) and
``count(entity_type)``, which is all a strategy needs to avoid collisions or number things.

Five strategies, matching the surrogate research (``docs/research/surrogates-crypto-and-keys.md``):

- :class:`Counter`: ``[PERSON_1]``, ``[CPR_2]``. The default. Bracketed typed tokens were
  the form LLMs altered least in the one benchmark found, and the counter is per project
  (persisted with the store), so the same person is ``[PERSON_1]`` in every document.
- :class:`KeyedWords`: HMAC-SHA-256 of the value under a secret key, rendered as readable
  words from a word list (``[PERSON:alder-brook]``, or name-shaped ``Alder Brook``). The
  same key gives the same surrogate on any machine without sharing a store, which is the
  property the vault lacks. Never unkeyed: a plain hash of a CPR number falls to enumeration.
- :class:`KeyedHash`: the same keyed hash, written as hex between delimiters
  (``##PERSON_3f9a1c2b7d##``). Delimited and fixed-shape, so a plain find-and-replace over
  the table restores the text (:func:`nyms.text.restore`), and deterministic under the key,
  so the same value is the same token in every process and on every machine with the key.
- :class:`RandomWords`: readable words from random bytes. A classic tokenisation vault.
- :class:`Aliases`: the user's own choice for some values ("call the landlord Mr Green"),
  with any other strategy as the fallback.

The rendering of bytes to words (:func:`words_from_bytes`) is separate from where the bytes
come from, and is the tool the user asked for ("a cryptographic hash mapped to a sequence of
letters that is actually readable"). It also stands alone:

>>> words_from_bytes(b'\\x00' * 8, n=2)
['aardvark', 'aardvark']
>>> Counter()('PERSON', 'Hans Jensen', vault=_EmptyVault())
'[PERSON_1]'
>>> KeyedWords(b'k' * 32)('CPR', '010190-1234', vault=_EmptyVault())
'[CPR:...]'
"""

from __future__ import annotations

import hashlib
import hmac
import re
import string
import secrets
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from importlib import resources
from typing import Protocol, runtime_checkable


@runtime_checkable
class Vault(Protocol):
    """What a strategy may ask of the mapping store."""

    def __contains__(self, surrogate: object) -> bool: ...

    def count(self, entity_type: str) -> int: ...


class _EmptyVault:
    def __contains__(self, surrogate):
        return False

    def count(self, entity_type):
        return 0


Strategy = Callable[..., str]  # (entity_type, value, *, vault) -> str


# --------------------------------------------------------------------------- rendering


@lru_cache(maxsize=None)
def default_wordlist() -> tuple[str, ...]:
    """The bundled EFF short wordlist 2.0: 1,296 common words with unique 3-letter prefixes.

    >>> len(default_wordlist())
    1296
    """
    text = (
        resources.files("nyms.data.wordlists")
        .joinpath("eff_short_wordlist_2_0.txt")
        .read_text("utf-8")
    )
    return tuple(
        line.split("\t")[-1].strip() for line in text.splitlines() if line.strip()
    )


def made_of_words(token: str, *, wordlist: Sequence[str] | None = None) -> bool:
    """Whether *token* is two or more words of *wordlist* (default: the EFF short list), as
    the word strategies issue them, and not a name that someone chose.

    >>> made_of_words("Aardvark Abandoned"), made_of_words("Aardvark"), made_of_words("Peter Han")
    (True, False, False)
    """
    words = _word_set() if wordlist is None else set(wordlist)
    parts = token.casefold().split()
    return len(parts) > 1 and all(w in words for w in parts)


@lru_cache(maxsize=1)
def _word_set() -> frozenset[str]:
    return frozenset(default_wordlist())


def words_from_bytes(
    data: bytes, *, n: int = 2, wordlist: Sequence[str] | None = None
) -> list[str]:
    """Render *data* as *n* words from *wordlist* (default: the EFF short list).

    The integer value of the bytes is written in base ``len(wordlist)``; the lowest *n*
    digits become words. Each word of the default list carries log2(1296) = 10.3 bits, so
    two words identify about 1.7 million values and three about 2.2 billion.

    >>> words_from_bytes(bytes([0, 0, 0, 1]), n=2)
    ['aardvark', 'abandoned']
    """
    words = default_wordlist() if wordlist is None else wordlist
    base = len(words)
    value = int.from_bytes(data, "big")
    out = []
    for _ in range(n):
        value, idx = divmod(value, base)
        out.append(words[idx])
    out.reverse()  # most significant word first, so it reads like a number
    return out


_CONSONANTS = "bdfgklmnprstvz"
_VOWELS = "aeiou"


def syllables_from_bytes(data: bytes, *, n: int = 3) -> str:
    """Render *data* as a pronounceable made-up word of *n* consonant-vowel syllables.

    Needs no word list and never collides with a dictionary word, at the cost of looking
    invented. 70 syllables, about 6.1 bits each.

    >>> syllables_from_bytes(b'\\x00\\x00\\x00', n=3)
    'bababa'
    """
    value = int.from_bytes(data, "big")
    out = []
    for _ in range(n):
        value, idx = divmod(value, len(_CONSONANTS) * len(_VOWELS))
        c, v = divmod(idx, len(_VOWELS))
        out.append(_CONSONANTS[c] + _VOWELS[v])
    return "".join(out)


def keyed_digest(key: bytes, entity_type: str, value: str) -> bytes:
    """HMAC-SHA-256 of ``entity_type || NUL || value`` under *key*.

    The type is part of the message so a person and a company with the same string get
    different surrogates. The key must be secret: with a public key this is an unkeyed hash
    and a low-entropy identifier (a CPR number, a phone number) is recovered by enumeration.
    """
    if len(key) < 16:
        raise ValueError("key must be at least 16 bytes")
    return hmac.new(
        key, f"{entity_type}\x00{value}".encode("utf-8"), hashlib.sha256
    ).digest()


# --------------------------------------------------------------------------- token shape

#: What each template field matches in an issued token.
_FIELD_SHAPES = {
    "type": r"[A-Z][A-Z_]*",
    "n": r"\d+",
    "digest": r"[0-9a-fA-F]{6,}",
}


def token_shape(template: str) -> re.Pattern:
    """The regex of the tokens a ``str.format`` *template* issues (``{type}``, ``{n}``,
    ``{digest}``). The one definition of a strategy's token shape: re-detection shielding,
    leftover tokens and the model candidate shield all read it.

    A template needs literal text (a delimiter) around its fields: a bare ``{digest}`` or
    ``{type}{n}`` would match ordinary numbers and codes, so it is refused.

    >>> bool(token_shape("##{digest}##").fullmatch("##3f9a1c2b7d##"))
    True
    >>> bool(token_shape("[{type}_{n}]").fullmatch("[PERSON_12]"))
    True
    >>> bool(token_shape("{{{digest}}}").fullmatch("{3f9a1c2b7d}"))
    True
    """
    parts = list(string.Formatter().parse(template))
    out = []
    for literal, field_name, _spec, _conv in parts:
        out.append(re.escape(literal))
        if field_name is not None:
            out.append(_FIELD_SHAPES.get(field_name, r"\S+?"))
    if not parts or parts[0][0] == "" or (parts[-1][1] is not None):
        raise ValueError(
            f"template {template!r} needs literal text (a delimiter) before its first "
            "field and after its last, or its tokens cannot be told from ordinary text"
        )
    return re.compile("".join(out))


# --------------------------------------------------------------------------- strategies


@dataclass
class Counter:
    """``[PERSON_1]``-style typed counters, numbered per entity type within the project."""

    template: str = "[{type}_{n}]"

    @property
    def token_re(self) -> re.Pattern:
        """The shape of the tokens this strategy issues."""
        return token_shape(self.template)

    def __call__(self, entity_type: str, value: str, *, vault: Vault) -> str:
        n = vault.count(entity_type) + 1
        while (s := self.template.format(type=entity_type, n=n)) in vault:
            n += 1
        return s


#: Templates per entity type for word surrogates. ``{words}`` is hyphen-joined lower case,
#: ``{Words}`` is capitalised and space-joined (name-shaped), ``{type}`` the entity type.
DEFAULT_WORD_TEMPLATES: dict[str, str] = {"PERSON": "{Words}", "ORG": "{Words}"}
DEFAULT_WORD_TEMPLATE = "[{type}:{words}]"


def _render(template: str, entity_type: str, words: Sequence[str]) -> str:
    return template.format(
        type=entity_type,
        words="-".join(words),
        Words=" ".join(w.capitalize() for w in words),
        joined="".join(words),
    )


@dataclass
class KeyedWords:
    """Keyed hash (HMAC-SHA-256) of the normalised value, rendered as readable words.
    Deterministic under one key: every spelling of a value ("HANS JENSEN" and "Hans Jensen",
    "010190 1234" and "010190-1234") gives the same words on any machine that has it, whichever
    it meets first."""

    key: bytes
    n_words: int = 2
    wordlist: Sequence[str] | None = None
    templates: Mapping[str, str] = field(
        default_factory=lambda: dict(DEFAULT_WORD_TEMPLATES)
    )
    default_template: str = DEFAULT_WORD_TEMPLATE

    def __call__(self, entity_type: str, value: str, *, vault: Vault) -> str:
        from nyms.mapping import normalise  # mapping imports this module

        digest = keyed_digest(self.key, entity_type, normalise(entity_type, value))
        template = self.templates.get(entity_type, self.default_template)
        n = self.n_words
        while True:
            s = _render(
                template,
                entity_type,
                words_from_bytes(digest, n=n, wordlist=self.wordlist),
            )
            if s not in vault:
                return s
            n += 1  # a collision with another value: one more word disambiguates


#: The keyed-hash token form: a ``##`` delimiter, the type, the hex digest, ``##``.
DEFAULT_HASH_TEMPLATE = "##{type}_{digest}##"


@dataclass
class KeyedHash:
    """HMAC-SHA-256 of the normalised value under *key*, as a delimited hex token.

    ``##EMAIL_3f9a1c2b7d##``: the type stays readable (an agent can still tell a person from
    an address), the digest says nothing without the key, and the ``##`` delimiters make
    every token unique as a substring, so restoring is a plain find-and-replace over the
    table. The value is normalised first (``Hans  JENSEN`` and ``Hans Jensen`` give one
    token), so the token can be recomputed without the table, which is what a search for a
    known name needs. *n_chars* hex characters (40 bits at 10) are lengthened by two on a
    collision with a token already issued. ``template="##{digest}##"`` drops the type.

    >>> k = KeyedHash(b'k' * 32)
    >>> t = k('EMAIL', 'A@B.dk', vault=_EmptyVault())
    >>> t.startswith('##EMAIL_') and t.endswith('##') and len(t) == len('##EMAIL_##') + 10
    True
    >>> t == k('EMAIL', ' a@b.dk ', vault=_EmptyVault())
    True
    """

    key: bytes
    n_chars: int = 10
    template: str = DEFAULT_HASH_TEMPLATE

    @property
    def token_re(self) -> re.Pattern:
        """The shape of the tokens this strategy issues."""
        return token_shape(self.template)

    def __call__(self, entity_type: str, value: str, *, vault: Vault) -> str:
        from nyms.mapping import normalise  # mapping imports this module

        digest = keyed_digest(
            self.key, entity_type, normalise(entity_type, value)
        ).hex()
        n = self.n_chars
        while True:
            s = self.template.format(type=entity_type, digest=digest[:n])
            if s not in vault or n >= len(digest):
                return s
            n += 2


@dataclass
class RandomWords:
    """Random readable words (a tokenisation vault): no key, no information about the value."""

    n_words: int = 2
    wordlist: Sequence[str] | None = None
    templates: Mapping[str, str] = field(
        default_factory=lambda: dict(DEFAULT_WORD_TEMPLATES)
    )
    default_template: str = DEFAULT_WORD_TEMPLATE

    def __call__(self, entity_type: str, value: str, *, vault: Vault) -> str:
        template = self.templates.get(entity_type, self.default_template)
        while True:
            s = _render(
                template,
                entity_type,
                words_from_bytes(
                    secrets.token_bytes(16), n=self.n_words, wordlist=self.wordlist
                ),
            )
            if s not in vault:
                return s


@dataclass
class Aliases:
    """The user's own surrogates for some values; *fallback* for the rest.

    Keys are compared casefolded and whitespace-collapsed.

    >>> a = Aliases({'Hans Jensen': 'Mr Green'}, fallback=Counter())
    >>> a('PERSON', 'hans  jensen', vault=_EmptyVault()), a('PERSON', 'Else Berg', vault=_EmptyVault())
    ('Mr Green', '[PERSON_1]')
    """

    aliases: Mapping[str, str]
    fallback: Strategy = field(default_factory=Counter)

    def __post_init__(self):
        self._lookup = {
            " ".join(k.casefold().split()): v for k, v in self.aliases.items()
        }

    @property
    def token_re(self) -> re.Pattern:
        """The shape of the tokens *fallback* issues (its ``AttributeError`` if it has none)."""
        return self.fallback.token_re

    def __call__(self, entity_type: str, value: str, *, vault: Vault) -> str:
        return self._lookup.get(" ".join(value.casefold().split())) or self.fallback(
            entity_type, value, vault=vault
        )


def readable(
    value: str,
    *,
    key: bytes,
    entity_type: str = "VALUE",
    n_words: int = 2,
    wordlist: Sequence[str] | None = None,
) -> str:
    """The stand-alone tool: a keyed hash of *value*, as readable words.

    >>> readable('010190-1234', key=b'0' * 32) == readable('010190-1234', key=b'0' * 32)
    True
    >>> readable('010190-1234', key=b'0' * 32) != readable('010190-1234', key=b'1' * 32)
    True
    """
    return "-".join(
        words_from_bytes(
            keyed_digest(key, entity_type, value), n=n_words, wordlist=wordlist
        )
    )
