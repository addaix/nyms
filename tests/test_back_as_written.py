"""What comes back is the text that went in: CRLF line ends, genitives, tokens without their
brackets, and names in link targets (nyms#187)."""

import os
import re
import time
import unicodedata
from urllib.parse import quote

import pytest

from nyms import Pseudonymiser
from nyms.detect import Span
from nyms.policy import Policy
from nyms.surrogates import KeyedHash, KeyedWords, RandomWords
from nyms.tree import pseudonymise_tree, reidentify_tree

KEY = b"k" * 32
SCALED = Policy.default(actions={"AMOUNT": "scale"})


def _p(**kwargs):
    return Pseudonymiser("t", store={}, key=KEY, **kwargs)


@pytest.mark.parametrize(
    "policy, text",
    [
        (Policy.narrative(), "Mødt 3. marts\r\n2023 kl. ti.\r\n"),
        (Policy.narrative(), "Mødt 3. marts\r\n2047 5869\r\n"),
        (Policy.narrative(), "Den 3. marts 2023\r\n23 45 67 89\r\n"),
        (Policy.narrative(), "Mette\r\nHolm kom 3 March,\r\n2023 og 4. maj 2023.\r\n"),
        (SCALED, "I alt DKK\r\n12.500 i går.\r\n"),
        (SCALED, "I alt 12.500\r\nkr. i går.\r\n"),
    ],
)
def test_a_moved_value_over_a_line_end_is_moved_back(policy, text):
    for written in (text, text.replace("\r\n", "\n")):
        p = _p(policy=policy)
        out = p.pseudonymise(written).text
        assert out != written and p.reidentify(out).text == written
        # what is put back is the same in a text that is not the one just made
        assert p.reidentify(out + "Slut.").text == written + "Slut."


@pytest.mark.parametrize(
    "strategy", [KeyedWords(KEY), RandomWords(), KeyedHash(KEY), None]
)
@pytest.mark.parametrize("genitive", ["s", "'s", "\u2019s"])
def test_a_genitive_of_a_known_name_comes_back(strategy, genitive):
    p = _p(**({"strategy": strategy} if strategy else {}))
    p.pseudonymise("Mette Vexholt kom.")
    text = f"Det var Mette Vexholt{genitive} brev."
    out = p.pseudonymise(text).text
    assert "Vexholt" not in out and p.reidentify(out).text == text


def test_an_alias_of_one_word_takes_no_genitive():
    p = _p(strategy=lambda entity_type, value, *, vault: "Grove")
    p.pseudonymise("Mette Vexholt kom.")
    assert p.reidentify("Groves og Grove").text == "Groves og Mette Vexholt"


@pytest.mark.parametrize("strategy", [None, KeyedHash(KEY)])
def test_a_token_without_its_marks_may_have_a_genitive(strategy):
    p = _p(**({"strategy": strategy} if strategy else {}))
    token = p.pseudonymise("Mette Vexholt").text.strip("[]#")
    assert p.reidentify(f"{token}s brev").text == "Mette Vexholts brev"
    assert p.reidentify(f"{token}st brev").text == f"{token}st brev"


def _round_trip(tmp_path, files, *, edit=lambda out: None):
    source = tmp_path / "source"
    source.mkdir()
    for name, text in files.items():
        (source / name).write_bytes(text.encode())
    p = _p()
    pseudonymise_tree(source, tmp_path / "out", pseudonymiser=p)
    edit(tmp_path / "out")
    reidentify_tree(tmp_path / "out", tmp_path / "back", pseudonymiser=p)
    return {f.name: f.read_bytes().decode() for f in (tmp_path / "back").iterdir()}


def test_crlf_line_ends_that_are_all_inside_values_come_back(tmp_path):
    files = {
        "a.txt": "Mette\r\nVexholt",
        "b.txt": "Mette\nVexholt",
        "c.txt": "Mette\r\nVexholt\r\n",
        "d.txt": "Mette Vexholt",
    }
    assert _round_trip(tmp_path, files) == files


def test_a_file_that_was_edited_gets_the_line_ends_it_has_now(tmp_path):
    def edit(out):
        (out / "a.txt").write_bytes((out / "a.txt").read_bytes() + b"\nSlut.\n")

    back = _round_trip(tmp_path, {"a.txt": "Mette\r\nVexholt"}, edit=edit)
    assert back == {"a.txt": "Mette\nVexholt\nSlut.\n"}


def _nfd(text):
    return unicodedata.normalize("NFD", text)


FILE = "Åse Nordvang aftale.txt"
TARGETS = {
    "Nordvang%20Byg%20ApS.txt": "Nordvang Byg ApS.txt",
    "M.Vexholt.txt": "M.Vexholt.txt",
    quote(FILE): FILE,
    quote(_nfd(FILE)): FILE,
    quote(_nfd(FILE)).replace("%CC%8A", "%cc%8a"): FILE,
    "Mette_Vexholt.txt": "Mette_Vexholt.txt",
}


@pytest.mark.parametrize("target", TARGETS)
def test_a_hidden_link_points_at_the_hidden_file(tmp_path, target):
    files = {
        "a.md": "Mette Vexholt og Åse Nordvang skrev.\n",
        TARGETS[target]: "Notat.\n",
        "links.md": f"[her]({target})\n",
    }

    def edit(out):
        link = (out / "links.md").read_text().split("(")[1].split(")")[0]
        assert (out / link.replace("%20", " ")).exists()
        assert not any(w in link for w in ("Vexholt", "Nordvang", "ngstr", "A%"))

    assert _round_trip(tmp_path, files, edit=edit) == files


@pytest.mark.parametrize("escape", ["%2B", "%5F", "%5f", "%2D", "%2E", "%20"])
def test_a_separator_may_be_escaped_in_a_link(tmp_path, escape):
    files = {
        "a.md": "Mette Vexholt skrev.\n",
        "links.md": f"[her](breve/Mette{escape}Vexholt.pdf)\n",
    }

    def edit(out):
        assert (out / "links.md").read_text() == "[her](breve/[PERSON_1].pdf)\n"

    assert _round_trip(tmp_path, files, edit=edit) == files


def test_a_lock_file_that_no_run_came_to_hold_is_removed(tmp_path):
    old, new = (tmp_path / f".nyms-partial-{c * 32}.new" for c in "ab")
    old.touch()
    new.touch()
    os.utime(old, (time.time() - 3600,) * 2)
    _round_trip(tmp_path, {"a.txt": "Mette Vexholt"})
    assert not old.exists() and new.exists()


@pytest.mark.parametrize("policy", ["default", "strict", "narrative"])
@pytest.mark.parametrize("end", ["\n", "\r\n"])
@pytest.mark.parametrize(
    "text",
    [
        "Mette Holm Jensen kom. Holm ringede. Jensen skrev. Holms brev.",
        "Mette Vexholt ringede.\nHr. Vexholt og fru Vexholt kom.",
        "Skrevet af Vexholt.\nMette Vexholt, formand",
        "Mette Vexholt kom.\nVEXHOLT SKREV",
        "Mette Vexholt kom 12. marts 2024 kl. 10.\nVexholt gik 13. marts 2024.",
    ],
)
def test_a_surname_alone_comes_back_alone(policy, end, text):
    text = text.replace("\n", end)
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=getattr(Policy, policy)())
    hidden = p.pseudonymise(text).text
    assert "exholt" not in hidden
    assert p.reidentify(hidden).text == text


def test_an_answer_gets_the_full_name():
    p = Pseudonymiser("t", store={}, key=b"k" * 32)
    hidden = p.pseudonymise("Mette Vexholt kom. Vexholt ringede.").text
    answer = "Svar til " + hidden.split(". ")[1]
    assert p.reidentify(answer).text == "Svar til Mette Vexholt ringede."


FULL, ALONE = "Mette Vexholt ringede.", "Vexholt ringede."


def test_the_same_output_of_another_text_gets_the_full_name():
    store = {}
    first = Pseudonymiser("t", store=store, key=KEY).pseudonymise(FULL).text
    again = Pseudonymiser("t", store=store, key=KEY)  # the project, opened again
    assert again.pseudonymise(ALONE).text == first
    assert again.reidentify(first).text == FULL
    p = _p()
    first = p.pseudonymise(FULL).text
    for i in range(80):  # more texts than it keeps the forms of
        p.pseudonymise(f"Sag {i} er lukket.")
    p.pseudonymise(ALONE)
    assert p.reidentify(first).text == FULL
    p.pseudonymise("Vexholt")
    assert p.reidentify("[PERSON_1]").text == "Mette Vexholt"  # the whole of a model's answer


def test_the_forms_of_a_text_have_a_surname_alone_as_itself():
    p = _p(policy=Policy.default(), names=["Mette Vexholt"])
    result = p.pseudonymise("Vexholt kom. Vexholt gik.")
    assert p.reidentify(result.text).text == "Mette Vexholt kom. Mette Vexholt gik."
    assert p.written_forms(result) == {"[PERSON_1]": ["Vexholt", "Vexholt"]}


@pytest.mark.parametrize(
    "policy, pattern, text",
    [
        (SCALED, r"(?i)quorn [\d.]+ kr\.", "Quorn 5.000 kr. og QUORN 5.000 KR."),
        (Policy.narrative(), r"A?\d\d\.?\d\d\.?\d{4}", "Se A12.03.2024 og A12032024."),
        (Policy.narrative(), r"(?i)quorn [\d.]+\d", "Quorn 12.03.2024 og QUORN 12.03.2024."),
    ],
)
def test_a_value_around_a_moved_date_or_amount_comes_back_unmoved(policy, pattern, text):
    def model(text):
        return [Span(m.start(), m.end(), "ORG", m[0], 0.95, "model") for m in re.finditer(pattern, text)]

    p = _p(policy=policy, post_detectors=[model])
    back = p.reidentify(p.pseudonymise(text).text).text
    assert back.casefold() == text.casefold()


@pytest.mark.parametrize("policy", ["default", "strict", "narrative"])
def test_the_rest_of_a_name_whose_first_word_has_a_token_of_its_own(policy):
    p = _p(policy=getattr(Policy, policy)(), names=["June Holm van der Vexholt"])
    for text in ("Set 5. June 2024 Holm van der Vexholt kom", "Holm van der Vexholt kom 5. June 2024"):
        assert p.reidentify(p.pseudonymise(text).text).text == text
