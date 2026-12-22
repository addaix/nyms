# nyms.keys

Key management for a single user or a small team: where the project’s secret lives.

The key is the “additional information” of GDPR Art. 4(5): whoever holds it and the mapping
store can re-identify. So it never sits next to the pseudonymised text, and never inside the
mapping store’s directory. Resolution order of [`resolve_key()`](#nyms.keys.resolve_key):

1. the environment, for CI and scripted use (hex or base64): `NYMS_KEY`, used as it is
   for **every** project (so under a keyed strategy one value gets one token in all of them,
   which links the projects); or `NYMS_ROOT_KEY`, a root from which each project gets its
   own key ([`derive_project_key()`](#nyms.keys.derive_project_key)). Setting both is an error. The root never replaces
   a key a project already has: a project with a key file keeps using it, and one keyed by a
   passphrase is refused, so what was made before the root stays readable. The first time the
   root keys a project, a marker (`<project>.root`, which holds no key) is left where
   its key file would be: from then on a run without the root refuses to make a random key for
   it, a run with the root refuses a key file that appeared since, and a run whose root gives
   the project another key (a changed root) is refused too: the marker holds a check of the
   key (`_key_check()`), which says neither the key nor the root;
2. a per-project key file under the user’s config dir (`~/.config/nyms/keys/<project>.key`,
   mode 0600), created with 32 random bytes on first use;
3. a passphrase, when one is given, derived with scrypt (stdlib) and a per-project salt
   stored next to the key file.

Replacements this seam allows: the `keyring` package (OS keychain), `config2py`’s layered
resolution, `age` recipients, an external KMS. Each is one `key=` argument to the
facade. Rotation is a new project (keyed-hash surrogates change with the key by construction;
counter surrogates survive it, since they live in the store).

```pycon
>>> import tempfile, os
>>> d = tempfile.mkdtemp()
>>> k1 = resolve_key('demo', key_dir=d, env_var=None)
>>> len(k1), k1 == resolve_key('demo', key_dir=d, env_var=None)
(32, True)
>>> derive_key('correct horse', salt=b'salt' * 4) == derive_key('correct horse', salt=b'salt' * 4)
True
```

### Module Attributes

| [`MIN_ROOT_KEY_BYTES`](#nyms.keys.MIN_ROOT_KEY_BYTES)   | shortest root key accepted, in bytes   |
|-----------------------------------------------------------------------|----------------------------------------|

### Functions

| [`config_dir`](#nyms.keys.config_dir)()                               | `$XDG_CONFIG_HOME/nyms` or `~/.config/nyms`.                                                                                                                                                                                                                 |
|---------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`data_dir`](#nyms.keys.data_dir)()                                 | `$XDG_DATA_HOME/nyms` or `~/.local/share/nyms`: where mapping stores live by default.                                                                                                                                                                        |
| [`decode_key`](#nyms.keys.decode_key)(text)                           | A key from its hex or base64 text form.                                                                                                                                                                                                                      |
| [`derive_key`](#nyms.keys.derive_key)(passphrase, \*, salt[, length]) | scrypt key derivation (stdlib).                                                                                                                                                                                                                              |
| [`derive_project_key`](#nyms.keys.derive_project_key)(root, project)          | The key of *project* under the root key *root*: HKDF-SHA256 (RFC 5869) with the project name as context, so no project's key reveals the root or another project's.                                                                                          |
| `key_path`(project, \*[, key_dir])                                                          |                                                                                                                                                                                                                                                              |
| [`private_secret`](#nyms.keys.private_secret)(path, \*[, create])         | The random secret in the file *path*, made (32 bytes, readable by its owner only, as a key file is) when it is missing and *create* is true; `None` when it is missing and *create* is false, or when it cannot be read, written, or is too short to be one. |
| [`resolve_key`](#nyms.keys.resolve_key)([project, env_var, ...])       | The project's key, by the resolution order in the module docstring.                                                                                                                                                                                          |

### nyms.keys.MIN_ROOT_KEY_BYTES *= 16*

shortest root key accepted, in bytes

### nyms.keys.config_dir()

`$XDG_CONFIG_HOME/nyms` or `~/.config/nyms`.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### nyms.keys.data_dir()

`$XDG_DATA_HOME/nyms` or `~/.local/share/nyms`: where mapping stores live by default.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### nyms.keys.decode_key(text)

A key from its hex or base64 text form.

```pycon
>>> decode_key('00' * 32) == bytes(32)
True
```

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)

### nyms.keys.derive_key(passphrase, `*`, salt, length=32)

scrypt key derivation (stdlib). Argon2id is the replacement when `argon2-cffi` is wanted.

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)

### nyms.keys.derive_project_key(root, project)

The key of *project* under the root key *root*: HKDF-SHA256 (RFC 5869) with the
project name as context, so no project’s key reveals the root or another project’s.
The name counts without its letter case, since on a case-insensitive disk two spellings
are one store.

```pycon
>>> root = bytes(range(32))
>>> len(derive_project_key(root, "a")), derive_project_key(root, "a") == derive_project_key(root, "b")
(32, False)
```

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)

### nyms.keys.private_secret(path, `*`, create=False)

The random secret in the file *path*, made (32 bytes, readable by its owner only, as a
key file is) when it is missing and *create* is true; `None` when it is missing and
*create* is false, or when it cannot be read, written, or is too short to be one. Never
raises: a caller that cannot have it goes on without it.

```pycon
>>> from tempfile import TemporaryDirectory
>>> with TemporaryDirectory() as d:
...     a = private_secret(Path(d) / "s", create=True)
...     (len(a), private_secret(Path(d) / "s") == a, private_secret(Path(d) / "t"))
(32, True, None)
```

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### nyms.keys.resolve_key(project='default', `*`, env_var='NYMS_KEY', root_env_var='NYMS_ROOT_KEY', key_dir=None, passphrase=None, create=True)

The project’s key, by the resolution order in the module docstring.

`env_var=None` ignores the environment altogether, the root key included.
Raises `FileNotFoundError` when no key exists and *create* is false, `ValueError`
when both environment variables are set, when either is set but empty, when
a *passphrase* is given while the root is set, when the root is set for a project
keyed by a passphrase, when a key or salt would be made for a project the root keys,
when the root is set for such a project and a key file has appeared since, or
([`OtherRootKeyError`](nyms.errors.html.md#nyms.errors.OtherRootKeyError)) when the root is another one than the project
was keyed by.

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)
