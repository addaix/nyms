"""Key management for a single user or a small team: where the project's secret lives.

The key is the "additional information" of GDPR Art. 4(5): whoever holds it and the mapping
store can re-identify. So it never sits next to the pseudonymised text, and never inside the
mapping store's directory. Resolution order of :func:`resolve_key`:

1. the environment, for CI and scripted use (hex or base64): ``NYMS_KEY``, used as it is
   for **every** project (so under a keyed strategy one value gets one token in all of them,
   which links the projects); or ``NYMS_ROOT_KEY``, a root from which each project gets its
   own key (:func:`derive_project_key`). Setting both is an error. The root never replaces
   a key a project already has: a project with a key file keeps using it, and one keyed by a
   passphrase is refused, so what was made before the root stays readable. The first time the
   root keys a project, a marker (``<project>.root``, which holds no key) is left where
   its key file would be: from then on a run without the root refuses to make a random key for
   it, a run with the root refuses a key file that appeared since, and a run whose root gives
   the project another key (a changed root) is refused too: the marker holds a check of the
   key (:func:`_key_check`), which says neither the key nor the root;
2. a per-project key file under the user's config dir (``~/.config/nyms/keys/<project>.key``,
   mode 0600), created with 32 random bytes on first use;
3. a passphrase, when one is given, derived with scrypt (stdlib) and a per-project salt
   stored next to the key file.

Replacements this seam allows: the ``keyring`` package (OS keychain), ``config2py``'s layered
resolution, ``age`` recipients, an external KMS. Each is one ``key=`` argument to the
facade. Rotation is a new project (keyed-hash surrogates change with the key by construction;
counter surrogates survive it, since they live in the store).

>>> import tempfile, os
>>> d = tempfile.mkdtemp()
>>> k1 = resolve_key('demo', key_dir=d, env_var=None)
>>> len(k1), k1 == resolve_key('demo', key_dir=d, env_var=None)
(32, True)
>>> derive_key('correct horse', salt=b'salt' * 4) == derive_key('correct horse', salt=b'salt' * 4)
True
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os
import re
import secrets
import warnings
from functools import lru_cache
from pathlib import Path

from nyms.errors import KeyTextError, OtherRootKeyError, WeakKeyWarning

KEY_BYTES = 32
DEFAULT_ENV_VAR = "NYMS_KEY"
DEFAULT_ROOT_ENV_VAR = "NYMS_ROOT_KEY"
#: shortest root key accepted, in bytes
MIN_ROOT_KEY_BYTES = 16
#: what to run for a key nobody can guess
RANDOM_KEY_COMMAND = 'python -c "import secrets; print(secrets.token_hex(32))"'
#: a key with fewer different bytes than this, or fewer different steps from one byte to
#: the next ("00112233..."), was typed: 16 random bytes have about 15 of each
MIN_DISTINCT_KEY_BYTES = 9
#: letters that go from one kind (a, A, 1, +) to another at fewer than this share of their
#: steps are words: about two steps in three do in random base64
MIN_KIND_CHANGES = 0.3
_PROJECT_KEY_CONTEXT = b"nyms project key v1:"
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2**15, 8, 1
_SCRYPT_MAXMEM = 2**27  # 128 MiB: 128 * r * n bytes plus headroom


def config_dir() -> Path:
    """``$XDG_CONFIG_HOME/nyms`` or ``~/.config/nyms``."""
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(
        os.path.expanduser("~"), ".config"
    )
    return Path(base) / "nyms"


def data_dir() -> Path:
    """``$XDG_DATA_HOME/nyms`` or ``~/.local/share/nyms``: where mapping stores live by default."""
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "share"
    )
    return Path(base) / "nyms"


def key_path(project: str, *, key_dir: str | os.PathLike | None = None) -> Path:
    _check_project_name(project)
    return (
        Path(key_dir) / f"{project}.key"
        if key_dir
        else config_dir() / "keys" / f"{project}.key"
    )


_PROJECT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def _check_project_name(project: str) -> None:
    """Project names are file-system safe: letters, digits, ``.``, ``_``, ``-``; no leading dot.

    >>> _check_project_name('case-2026')
    >>> _check_project_name('.hidden')  # doctest: +IGNORE_EXCEPTION_DETAIL
    Traceback (most recent call last):
        ...
    ValueError: not a valid project name: '.hidden'
    """
    if not _PROJECT_RE.fullmatch(project or ""):
        raise ValueError(f"not a valid project name: {project!r}")


def decode_key(text: str) -> bytes:
    """A key from its hex or base64 text form.

    >>> decode_key('00' * 32) == bytes(32)
    True
    """
    text = text.strip()
    try:
        return bytes.fromhex(text)
    except ValueError:
        pass
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as e:
        raise KeyTextError("key text is neither hex nor base64") from e


def looks_typed(text: str) -> bool:
    """Whether *text*, a key in hex or base64, looks like one someone typed rather than one
    a machine drew: few different bytes or a count ("00112233..."), bytes that are readable
    text, or base64 that reads as words. It does not find every weak key: base64 that mixes
    its letters as a password does, or text in another encoding than UTF-8, passes. A random
    one of 32 bytes is taken for typed less than once in ten thousand, one of 16 bytes in
    base64 about once in 500.

    >>> looks_typed("a" * 32), looks_typed("CorrectHorseBatteryStaple123")
    (True, True)
    >>> looks_typed("00112233445566778899aabbccddeeff")
    True
    >>> looks_typed("8f1c0b7ad25e4396f0b81d6c3a9e5274")
    False
    """
    text = text.strip()
    key = decode_key(text)
    if len(set(key)) < MIN_DISTINCT_KEY_BYTES:
        return True
    steps = {(b - a) % 256 for a, b in zip(key, key[1:])}
    if len(key) >= MIN_ROOT_KEY_BYTES and len(steps) < MIN_DISTINCT_KEY_BYTES:
        return True
    try:
        inner = " ".join(key.decode("utf-8").split())
    except UnicodeDecodeError:
        inner = ""
    if inner and inner.isprintable():
        try:  # a random key written in hex, and that in base64 again, is still random
            return len(decode_key(inner)) < MIN_ROOT_KEY_BYTES or looks_typed(inner)
        except ValueError:
            return True
    try:
        bytes.fromhex(text)
        return False
    except ValueError:
        pass

    def kind(c: str) -> str:
        return "a" if c.islower() else "A" if c.isupper() else "1" if c.isdigit() else c

    kinds = [kind(c) for c in text.rstrip("=")]
    changes = sum(a != b for a, b in zip(kinds, kinds[1:]))
    return changes < MIN_KIND_CHANGES * (len(kinds) - 1)


def _decode_env_key(name: str, text: str) -> bytes:
    """:func:`decode_key` of the environment variable *name*, named when it cannot be read."""
    try:
        return decode_key(text)
    except KeyTextError as e:
        raise KeyTextError(
            f"{name}: {e}; to make a random key: {RANDOM_KEY_COMMAND}"
        ) from e


def _warn_if_typed(text: str, name: str) -> None:
    """Warn when the key in the environment variable *name* looks typed."""
    if looks_typed(text):
        warnings.warn(
            f"{name} may have been typed, not drawn at random: whoever gets a pseudonymised "
            f"folder could then guess it from the manifest. To make a random key: "
            f"{RANDOM_KEY_COMMAND} "
            "(for new projects: what was made under the key set now needs that key)",
            WeakKeyWarning,
            stacklevel=3,
        )


def derive_key(passphrase: str, *, salt: bytes, length: int = KEY_BYTES) -> bytes:
    """scrypt key derivation (stdlib). Argon2id is the replacement when ``argon2-cffi`` is wanted."""
    return hashlib.scrypt(
        passphrase.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        maxmem=_SCRYPT_MAXMEM,
        dklen=length,
    )


def derive_project_key(root: bytes, project: str) -> bytes:
    """The key of *project* under the root key *root*: HKDF-SHA256 (RFC 5869) with the
    project name as context, so no project's key reveals the root or another project's.
    The name counts without its letter case, since on a case-insensitive disk two spellings
    are one store. (Where they are two stores, both have one key; changing that now would
    change the key of every project with a capital in its name.)

    >>> root = bytes(range(32))
    >>> len(derive_project_key(root, "a")), derive_project_key(root, "a") == derive_project_key(root, "b")
    (32, False)
    """
    _check_project_name(project)
    if len(root) < MIN_ROOT_KEY_BYTES:
        raise ValueError(f"a root key needs at least {MIN_ROOT_KEY_BYTES} bytes")
    pseudo_random = hmac.new(bytes(32), root, hashlib.sha256).digest()
    info = _PROJECT_KEY_CONTEXT + project.casefold().encode("utf-8")
    return hmac.new(pseudo_random, info + b"\x01", hashlib.sha256).digest()


def _create_private(path: Path, data: bytes, *, secret: bool = True) -> None:
    """Create *path* holding *data*, readable by its owner only, unless it already exists.

    It appears with its whole content: another process must never read a key that is still
    being written. If two create it at once, the first one's content stays. A
    folder that was there is closed to others only for a *secret*.
    """
    made = not path.parent.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    if secret or made:
        try:
            os.chmod(path.parent, 0o700)
        except OSError:
            pass

    def write_new(target: Path) -> None:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)

    staging = path.with_name(f".{secrets.token_hex(8)}.tmp")
    write_new(staging)
    try:
        os.link(staging, path)  # fails if it exists, never overwrites
    except FileExistsError:
        pass
    except (
        OSError
    ):  # a disk without hard links: a rename under a lock, never half a key
        from nyms.mapping import file_lock

        with file_lock(path.with_name(f".{path.name}.lock")):
            if not path.exists():
                os.replace(staging, path)
    finally:
        staging.unlink(missing_ok=True)


def _read_secret(path: Path) -> bytes:
    data = path.read_bytes()
    if len(data) < MIN_ROOT_KEY_BYTES:
        raise ValueError(
            f"{path.name} holds {len(data)} bytes, too few for a key or salt: it is damaged"
        )
    return data


#: what the marker beside a project's key path says to whoever opens it
_ROOT_MARKER = (
    b"nyms: this project's key is derived from the root key (NYMS_ROOT_KEY).\n"
    b"This file holds no key. Without it, a run that lacks the root key would make a random "
    b"one.\n"
)

#: the line of the marker that tells a changed root key: ``check: <salt>:<digest>``
_CHECK_LINE = re.compile(rb"^check: ([0-9a-f]{32}):([0-9a-f]{64})\s*$", re.MULTILINE)
_CHECK_CONTEXT = b"nyms root marker v1:"
#: what a Python without scrypt raises, or a system that refuses it its 32 MiB: the key is
#: made without scrypt, so a project must go on without the check
_NO_SCRYPT = (AttributeError, ValueError, MemoryError)


@lru_cache(maxsize=32)
def _key_check(key: bytes, salt: bytes) -> str:
    """What the marker holds of a project's *key*: its scrypt digest over a random *salt*, so
    that a root someone chose badly is no cheaper to guess from it than a passphrase, and
    that two projects under one root cannot be linked by it. Kept per process, since a run
    asks for its key many times."""
    return derive_key(key.hex(), salt=_CHECK_CONTEXT + salt).hex()


def _fits_marker(marker: Path, key: bytes) -> bool | None:
    """Whether *key* is the one the *marker* was left for; ``None`` when it does not say (there
    is none, it cannot be read, or it holds no check) or scrypt cannot run here."""
    try:
        found = _CHECK_LINE.search(marker.read_bytes())
    except OSError:
        return None
    if found is None:
        return None
    salt, digest = (part.decode() for part in found.groups())
    try:
        check = _key_check(key, bytes.fromhex(salt))
    except _NO_SCRYPT:
        return None
    return hmac.compare_digest(check, digest)


def _mark_rooted(marker: Path, key: bytes) -> None:
    """Leave the *marker*, or give one without a check its check. Where it cannot be written
    (a read-only config folder) the key is still the right one, so the run goes on; where
    scrypt cannot run, the marker is left without its check, for a later run to add."""

    def check() -> bytes:
        salt = secrets.token_bytes(16)
        try:
            return f"check: {salt.hex()}:{_key_check(key, salt)}\n".encode()
        except _NO_SCRYPT:
            return b""

    try:
        if not marker.exists():
            _create_private(marker, _ROOT_MARKER + check(), secret=False)
        # nyms 0.0.77 to 0.0.82 left it so, and a copy may have changed its line ends
        elif marker.read_bytes().replace(b"\r\n", b"\n") == _ROOT_MARKER:
            with marker.open("ab") as f:
                f.write(check())
    except OSError:
        pass


def private_secret(path: str | os.PathLike, *, create: bool = False) -> bytes | None:
    """The random secret in the file *path*, made (32 bytes, readable by its owner only, as a
    key file is) when it is missing and *create* is true; ``None`` when it is missing and
    *create* is false, or when it cannot be read, written, or is too short to be one. Never
    raises: a caller that cannot have it goes on without it.

    >>> from tempfile import TemporaryDirectory
    >>> with TemporaryDirectory() as d:
    ...     a = private_secret(Path(d) / "s", create=True)
    ...     (len(a), private_secret(Path(d) / "s") == a, private_secret(Path(d) / "t"))
    (32, True, None)
    """
    path = Path(path)
    try:
        if not path.exists():
            if not create:
                return None
            _create_private(path, secrets.token_bytes(32))
        if not path.is_file():
            return None
        return _read_secret(path)
    except (OSError, ValueError):
        return None


def resolve_key(
    project: str = "default",
    *,
    env_var: str | None = DEFAULT_ENV_VAR,
    root_env_var: str | None = DEFAULT_ROOT_ENV_VAR,
    key_dir: str | os.PathLike | None = None,
    passphrase: str | None = None,
    create: bool = True,
) -> bytes:
    """The project's key, by the resolution order in the module docstring.

    ``env_var=None`` ignores the environment altogether, the root key included.
    Raises ``FileNotFoundError`` when no key exists and *create* is false, ``ValueError``
    when both environment variables are set, when either is set but empty, when
    a *passphrase* is given while the root is set, when the root is set for a project
    keyed by a passphrase, when a key or salt would be made for a project the root keys,
    when the root is set for such a project and a key file has appeared since, or
    (:class:`~nyms.errors.OtherRootKeyError`) when the root is another one than the project
    was keyed by. Warns (:class:`~nyms.errors.WeakKeyWarning`) when the environment's key
    looks typed (:func:`looks_typed`).
    """
    raw = os.environ.get(env_var) if env_var else None
    root = os.environ.get(root_env_var) if env_var and root_env_var else None
    if (
        raw is not None and not raw.strip()
    ):  # e.g. `export NYMS_KEY=$(cmd)` where cmd failed
        raise ValueError(f"{env_var} is set but empty")
    if raw and root:
        raise ValueError(
            f"both {env_var} and {root_env_var} are set: keep {env_var} to go on reading "
            f"what was made under it, or {root_env_var} for one key per project"
        )
    if raw:
        key = _decode_env_key(env_var, raw)
        _warn_if_typed(raw, env_var)
        return key
    path = key_path(project, key_dir=key_dir)
    marker = path.with_name(f"{project}.root")

    def refuse_if_rooted():
        name = root_env_var or DEFAULT_ROOT_ENV_VAR
        if marker.exists():
            raise ValueError(
                f"project {project!r} is keyed by the root key ({name}), which "
                "is not in use here: a new key would not read what was made under it. Set "
                f"{name}, pass the key yourself, or, to start again with a new key, move "
                f"{marker.name} away"
            )

    if root is not None:
        if not root.strip():  # e.g. `export NYMS_ROOT_KEY=$(cmd)` where cmd failed
            raise ValueError(f"{root_env_var} is set but empty")
        if passphrase is not None:
            raise ValueError(
                f"a passphrase was given while {root_env_var} is set: unset one of them"
            )
        if path.exists():
            if marker.exists():
                raise ValueError(
                    f"project {project!r} was keyed by {root_env_var} and a key file, "
                    f"{path.name}, has appeared since: move that file away to go on with the "
                    f"root key, or unset {root_env_var} to read what was made under the file"
                )
            return _read_secret(path)  # made before the root: keep reading what it made
        if path.with_suffix(".salt").exists():
            raise ValueError(
                f"project {project!r} is keyed by a passphrase: unset {root_env_var} "
                "and pass the passphrase"
            )
        key = derive_project_key(_decode_env_key(root_env_var, root), project)
        _warn_if_typed(root, root_env_var)
        fits = _fits_marker(marker, key)
        if create and fits is None:
            _mark_rooted(marker, key)
            fits = _fits_marker(marker, key)  # another run may have left its own first
        if fits is False:
            raise OtherRootKeyError(
                f"project {project!r} was keyed by another {root_env_var} than the one set "
                "now, under which its values would get other tokens: set the one it was, or, "
                f"to go on under the one set now, move {marker.name} away"
            )
        return key
    if passphrase is not None:
        salt_path = path.with_suffix(".salt")
        if not salt_path.exists():
            if not create:
                raise FileNotFoundError(salt_path)
            refuse_if_rooted()
            _create_private(salt_path, secrets.token_bytes(16))
        return derive_key(passphrase, salt=_read_secret(salt_path))
    if not path.exists():
        if not create:
            raise FileNotFoundError(path)
        refuse_if_rooted()
        _create_private(path, secrets.token_bytes(KEY_BYTES))
    return _read_secret(path)
