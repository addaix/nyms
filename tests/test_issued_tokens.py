"""Tokens are known by what the project issued, not by one shape; the words of a value are the
same however it is written. Synthetic text, invented names."""

import pytest

from nyms.errors import DeidentificationError
from nyms.mapping import MappingStore
from nyms.surrogates import Aliases, Counter, KeyedHash, KeyedWords, RandomWords

KEY = b"k" * 32
STRATEGIES = ["counter", "keyed-hash", "keyed-words", "random-words"]


@pytest.fixture
def env(monkeypatch, tmp_path):
    import nyms.text

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("NYMS_KEY", KEY.hex())
    nyms.text._cache.clear()
    yield tmp_path
    nyms.text._cache.clear()


def _project(name, **settings):
    from nyms.settings import configure

    configure(name, **settings)
    return name


# ------------------------------------------------------------------- a typed value


@pytest.mark.parametrize("detection", ["deterministic", "jev"])
@pytest.mark.parametrize("strategy", STRATEGIES)
def test_a_token_given_as_a_typed_value_stays_as_it_is(env, strategy, detection):
    from nyms.text import pseudonymise_text, reidentify_text, table

    p = _project("typed", strategy=strategy, detection=detection)
    token = pseudonymise_text("Marta Quorndahl", project=p, as_type="PERSON")
    assert pseudonymise_text(token, project=p, as_type="PERSON") == token
    assert set(table(p).values()) == {"Marta Quorndahl"}
    assert reidentify_text(token, project=p) == "Marta Quorndahl"


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_a_token_among_other_text_is_refused(env, strategy):
    from nyms.text import pseudonymise_text, table

    p = _project("among", strategy=strategy)
    token = pseudonymise_text("Marta Quorndahl", project=p, as_type="PERSON")
    before = table(p)
    with pytest.raises(DeidentificationError, match="token"):
        pseudonymise_text(f"{token} fan", project=p, as_type="PERSON")
    assert table(p) == before


@pytest.mark.parametrize("ending", ["s", "'s", "\u2019s", "'"])
def test_a_token_in_the_genitive_is_that_token(env, ending):
    from nyms.text import pseudonymise_text, table

    p = _project("genitive", strategy="keyed-words")
    token = pseudonymise_text("Marta Quorndahl", project=p, as_type="PERSON")
    given = token + ending
    assert pseudonymise_text(given, project=p, as_type="PERSON") == given
    assert set(table(p).values()) == {"Marta Quorndahl"}


@pytest.mark.parametrize("strategy", STRATEGIES)
@pytest.mark.parametrize("around", ["x{}", "{}x", "mail:{}", "Zorb {} Vexholt"])
def test_a_token_joined_to_other_text_is_refused(env, strategy, around):
    from nyms.text import pseudonymise_text

    p = _project("joined", strategy=strategy)
    token = pseudonymise_text("zorb@example.org", project=p, as_type="EMAIL")
    with pytest.raises(DeidentificationError, match="token"):
        pseudonymise_text(around.format(token), project=p, as_type="EMAIL")


def test_a_token_of_an_earlier_value_of_the_same_dry_run_is_known(env):
    from nyms.text import pseudonymise_texts, table

    p = _project("dry-run", strategy="keyed-words")
    given = {"project": p, "as_type": "PERSON", "learn": False}
    (token,) = pseudonymise_texts(["Marta Quorndahl"], **given)
    assert pseudonymise_texts(["Marta Quorndahl", token], **given) == [token, token]
    assert not table(p)


def test_a_column_of_names_does_not_compile_the_detectors_for_each(env, monkeypatch):
    from nyms.core import Pseudonymiser
    from nyms.text import pseudonymise_texts

    calls = []
    known = Pseudonymiser._known
    monkeypatch.setattr(
        Pseudonymiser, "_known", lambda self: calls.append(1) or known(self)
    )
    names = [f"Zorb Quorndahl{'abcdefghij'[i]}" for i in range(10)]
    out = pseudonymise_texts(names, project=_project("column"), as_type="PERSON")
    assert len(set(out)) == 10 and len(calls) <= 1


@pytest.mark.parametrize("strategy", STRATEGIES)
@pytest.mark.parametrize(
    "code, name",
    [
        ("Han", "Hans"),
        ("Jame", "James"),
        ("Han", "Hans Jensen"),
        ("Peter Han", "Peter Hans"),
    ],
)
def test_a_name_that_is_a_code_name_and_an_s_is_a_name(env, strategy, code, name):
    from nyms.settings import pseudonymiser
    from nyms.text import pseudonymise_text, table

    p = _project("code", strategy=strategy)
    pseudonymiser(p).mapping.add("PERSON", "Marta Quorndahl", surrogate=code)
    out = pseudonymise_text(name, project=p, as_type="PERSON")
    assert name not in out and name in table(p).values()
    for given in (code, code + "'s", code + "\u2019s"):
        assert pseudonymise_text(given, project=p, as_type="PERSON") == given


@pytest.mark.parametrize("strategy", STRATEGIES)
@pytest.mark.parametrize(
    "code, name",
    [
        ("J.", "J.S"),
        ("Mr. X.", "Mr. X.S"),
        ("Green", "Eva Green"),
        ("Han", "Kim Han"),
        ("Han", "Han-Peter"),
    ],
)
def test_a_name_that_holds_a_code_name_gets_a_token(env, strategy, code, name):
    from nyms.settings import pseudonymiser
    from nyms.text import pseudonymise_text, table

    p = _project("holds", strategy=strategy)
    pseudonymiser(p).mapping.add("PERSON", "Marta Quorndahl", surrogate=code)
    out = pseudonymise_text(name, project=p, as_type="PERSON")
    assert out != name and name in table(p).values()


def test_a_column_looks_at_the_store_once(env, monkeypatch):
    from nyms.text import pseudonymise_texts

    p = _project("known", strategy="keyed-words")
    names = [f"Zorb Quorndahl{'abcdefghij'[i]}" for i in range(10)]
    tokens = pseudonymise_texts(names, project=p, as_type="PERSON")
    calls = []
    refresh = MappingStore._refresh_if_changed
    monkeypatch.setattr(
        MappingStore,
        "_refresh_if_changed",
        lambda self: calls.append(1) or refresh(self),
    )
    assert pseudonymise_texts(tokens, project=p, as_type="PERSON") == tokens
    assert len(calls) <= 2


def test_a_token_issued_without_learning_is_no_token_of_the_project(env):
    from nyms.text import pseudonymise_text, table

    p = _project("dry", strategy="random-words")
    words = pseudonymise_text("Zorb Vexholt", project=p, as_type="PERSON", learn=False)
    pseudonymise_text(words, project=p, as_type="PERSON")
    assert set(table(p).values()) == {words}  # a name like any other


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_the_projects_strategy_is_there_when_the_detectors_are_bound(env, strategy):
    from nyms.settings import make_strategy, pseudonymiser

    p = pseudonymiser(_project("bound", strategy=strategy, detection="jev"))
    want = make_strategy(strategy, lambda: KEY)
    assert type(p.mapping.strategy) is type(want)
    if hasattr(want, "token_re"):
        assert p.token_re == want.token_re
        bound = [d for d in (*p.detectors, *p.post_detectors) if hasattr(d, "token_re")]
        assert bound and all(d.token_re == want.token_re for d in bound)


def test_aliases_have_the_token_shape_of_their_fallback():
    assert Aliases({}, fallback=Counter()).token_re == Counter().token_re
    assert not hasattr(Aliases({}, fallback=RandomWords()), "token_re")


# ------------------------------------------------------------------- keyed words


@pytest.mark.parametrize(
    "entity_type, written",
    [
        ("PERSON", ["Hans Jensen", "HANS JENSEN", " Hans  Jensen", "hans jensen"]),
        ("PERSON", ["Rose O'Quorn", "Rose O\u2019Quorn"]),
        ("CPR", ["010190-1234", "010190 1234", "0101901234"]),
        ("PHONE", ["12 34 56 78", "12345678"]),
        ("EMAIL", ["Ada@Example.org", "ada@example.org"]),
        ("IBAN", ["DK50 0040 0440 1162 43", "DK5000400440116243"]),
    ],
)
@pytest.mark.parametrize("strategy", [KeyedWords, KeyedHash])
def test_every_spelling_of_a_value_gets_one_token_on_any_machine(
    strategy, entity_type, written
):
    issued = {
        strategy(KEY)(entity_type, value, vault=MappingStore({})) for value in written
    }
    assert len(issued) == 1


def test_words_a_store_holds_already_stay_the_same():
    store = {}
    earlier = MappingStore(store, strategy=RandomWords())  # as if by an earlier version
    was = earlier.add("PERSON", "HANS JENSEN", surrogate="Alder Brook")
    now = MappingStore(store, strategy=KeyedWords(KEY))
    for written in ("HANS JENSEN", "Hans Jensen"):
        assert now.resolve("PERSON", written) == (was, "")
    assert now.original("Alder Brook") == "HANS JENSEN"


def test_two_values_whose_words_collide_get_two_tokens():
    class OneWord(KeyedWords):
        """Every value starts with the same two words."""

    m = MappingStore({}, strategy=OneWord(KEY, wordlist=["alder"] * 7 + ["brook"]))
    tokens = {m.resolve("PERSON", f"Zorb Quorndahl{c}")[0] for c in "abcdefgh"}
    assert len(tokens) == 8


# ------------------------------------------------------------------- merging, policies


def test_a_record_in_the_curly_spelling_merges_where_both_are_held():
    def record(token, name):
        m = MappingStore({}, strategy=Counter())
        m.add("PERSON", name, surrogate=token)
        return dict(m._store)

    typed = record("[PERSON_1]", "Rose O'Quorn")
    curly = record("[PERSON_2]", "Rose O\u2019Quorn")
    held = MappingStore({**typed, **curly})
    assert held.merge(curly) and held.merge(typed)
    # a third token for a name that has one is still refused
    assert not held.merge(record("[PERSON_3]", "Rose O\u2019Quorn"))
    assert not held.merge(record("[PERSON_3]", "Rose O'Quorn"))


def test_a_token_that_stands_for_another_value_is_never_overwritten():
    held = MappingStore({}, strategy=Counter())
    held.add("PERSON", "Hans Jensen", surrogate="[PERSON_1]")
    other = MappingStore({}, strategy=Counter())
    other.add("PERSON", "Marta Quorndahl", surrogate="[PERSON_1]")
    assert not held.merge(dict(other._store))
    assert held.original("[PERSON_1]") == "Hans Jensen"


def test_an_unknown_policy_is_named_with_the_ones_there_are():
    from nyms import tools

    for verb in (tools.detect, tools.pseudonymise):
        with pytest.raises(ValueError, match="unknown policy 'strickt'.*'strict'"):
            verb("Hans Jensen", policy="strickt")


def test_the_server_tells_a_model_which_policies_there_are(tmp_path):
    pytest.importorskip("py2mcp")
    import asyncio

    from fastmcp import Client

    from nyms.mcp_server import mk_server

    async def call():
        async with Client(mk_server(root=tmp_path)) as client:
            return await client.call_tool(
                "detect",
                {"text": "Hans Jensen", "policy": "strickt"},
                raise_on_error=False,
            )

    said = asyncio.run(call()).content[0].text
    assert "unknown policy" in said and "strict" in said
