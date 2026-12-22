"""Names beside a VAT number, an IBAN, a phone or CPR number, or a street: each is read to
its own end, so none of them stays in clear (nyms#105, nyms#154, nyms#155)."""

import re
import time

import pytest

from nyms import Pseudonymiser
from nyms.detect import detect
from nyms.policy import Policy


def _p(policy=None, **kwargs):
    return Pseudonymiser("t", store={}, key=b"k" * 32, policy=policy, **kwargs)


def _read(text):
    return [(s.entity_type, s.text) for s in detect(text)]


POLICIES = [Policy.default(), Policy.strict(), Policy.narrative()]


@pytest.mark.parametrize("policy", POLICIES, ids=lambda p: p.name)
@pytest.mark.parametrize("name", ["Anne Berg", "Anne Berg Holm", "Anne von Berg"])
@pytest.mark.parametrize(
    "number",
    ["DK 10150817", "DK10150817", "DK5000400440116243", "DK50 0040 0440 1162 43"],
)
def test_a_name_ends_before_a_vat_number_or_iban(policy, name, number):
    p, text = _p(policy), f"{name} {number} er kunde."
    out = p.pseudonymise(text).text
    if p.policy.wants("CVR"):  # a narrative keeps company numbers
        assert not re.search(r"\d{4}", out), out
    assert "Berg" not in out and "Anne" not in out
    assert p.reidentify(out).text == text


@pytest.mark.parametrize("policy", POLICIES, ids=lambda p: p.name)
@pytest.mark.parametrize(
    "name, particle, street",
    [
        ("Anne", "da", "Vestergade 12"),
        ("Mette Holm", "af", "Nørregade 12"),
        ("Mette Holm", "da", "Baggesens Vej 12"),
        ("Mette af Dahl", "", "Strandvejen 12"),
    ],
)
def test_a_name_ends_before_the_street_after_a_particle(policy, name, particle, street):
    text = " ".join(filter(None, [name, particle, street, "blev solgt."]))
    p = _p(policy)
    out = p.pseudonymise(text).text
    assert not re.search(r"(?<!_)\d", out), out
    assert not any(w in out for w in name.split() if w != "af"), out
    assert p.reidentify(out).text == text


@pytest.mark.parametrize(
    "text",
    ["Anne von Lindholm 12 år", "Quorn von Berg Nørregade 26B.", "Bo af Jensen Vestergade 5"],
)
def test_a_surname_after_a_particle_never_comes_out_of_what_hides_it(text):
    out = _p().pseudonymise(text).text
    assert not any(w in out for w in ("Lindholm", "Berg", "Jensen")), out


@pytest.mark.parametrize("policy", POLICIES, ids=lambda p: p.name)
@pytest.mark.parametrize("name", ["Mette Jensen", "Mette Holm Jensen", "Mette von Jensen"])
@pytest.mark.parametrize("lead", ["Dear {}\n", "Kære Mette\n", "To: ", ""])
def test_a_name_line_is_no_part_of_the_street_below_it(policy, name, lead):
    text = f"{lead.format(name)}{name}\nNørregade 4, 2. tv.\nJensen ringer."
    out = _p(policy).pseudonymise(text).text
    assert "Jensen" not in out and "Mette" not in out and "Nørregade" not in out
    assert not re.search(r"(?<!_)\d", out), out


def test_the_name_twice_over_a_street_is_one_person():
    text = "Dear Mette Jensen\nMette Jensen\nNørregade 4"
    p = _p()
    out = p.pseudonymise(text).text
    assert out == "Dear [PERSON_1]\n[PERSON_1]\n[ADDRESS_1]"
    assert p.reidentify(out).text == text


@pytest.mark.parametrize(
    "text",
    [
        "Han bor på Hans Christian\nAndersens Vej 3 i dag.",  # a street wrapped in a sentence
        "Quorndahl\nMette Jensen\nNørregade 4",  # no name covers the first line
    ],
)
def test_what_no_name_covers_stays_in_the_address(text):
    out = _p().pseudonymise(text).text
    assert not any(w in out for w in ("Christian", "Andersens", "Quorndahl", "Nørregade"))


@pytest.mark.parametrize("gap", [" ", ", ", "\n", "\xa0"])
@pytest.mark.parametrize(
    "number, kind", [("23456789", "PHONE"), ("010190 1234", "CPR")]
)
def test_a_plain_number_after_a_full_name_is_hidden(gap, number, kind):
    p, text = _p(), f"Mette Holm{gap}{number}"
    out = p.pseudonymise(text).text
    assert out == f"[PERSON_1]{gap}[{kind}_1]"
    assert p.reidentify(out).text == text


@pytest.mark.parametrize(
    "text", ["Sagen 23456789 er lukket.", "Mette 23456789", "Mette Holm sag 23456789"]
)
def test_a_plain_number_elsewhere_is_scored_as_before(text):
    assert ("PHONE", "23456789") in _read(text)
    assert "23456789" in _p().pseudonymise(text).text


def test_many_names_and_streets_take_linear_time():
    def seconds(n):
        text = "\n".join(
            f"Dear Mette Jensen\nMette Jensen\nNørregade {i % 90 + 1}\nAnne Berg DK 10150817\n"
            for i in range(n)
        )
        start = time.perf_counter()
        detect(text)
        return time.perf_counter() - start

    seconds(50)
    assert seconds(1600) < 12 * seconds(400) + 0.5


ALL = [*POLICIES, Policy.identifiers()]


@pytest.mark.parametrize("policy", ALL, ids=lambda p: p.name)
@pytest.mark.parametrize(
    "text",
    [
        "CPR 010190-1234\nMette Holm Jensen\nVestergade 12",
        "Mette Jensen 010190-1234\nMette Jensen\nVestergade 12\n8000 Aarhus C",
        "Karen Damgaard 010190-1234\nKaren Damgaard\nPeter Bangs Vej 7",
        "Mette Holm Jensen 010190-1234\nMette Holm Jensen ringer.",
    ],
)
def test_the_end_of_a_cpr_number_is_no_postcode(policy, text):
    p = _p(policy)
    out = p.pseudonymise(text).text
    assert "0101" not in out and "1234" not in out
    if policy.wants("PERSON"):
        assert not re.search("Mette|Holm|Jensen|Karen|Damgaard", out), out
    assert p.reidentify(out).text == text


@pytest.mark.parametrize("policy", POLICIES, ids=lambda p: p.name)
def test_a_number_at_the_end_of_a_line_takes_no_name_or_street_as_its_town(policy):
    p, text = _p(policy), "Mette Holm\nKaren Holm 4711\nPeter Bangs Vej 73"
    out = p.pseudonymise(text).text
    assert not re.search(r"[A-Z][a-z]|(?<!_)\d", out), out
    assert p.reidentify(out).text == text


def test_a_postcode_wrapped_from_its_town_is_still_one():
    assert ("POSTCODE_CITY", "8000\nAarhus C") in _read("Hun bor i 8000\nAarhus C nu.")


def test_a_couple_above_a_street_is_two_people():
    p, text = _p(), "Mette Jensen\nLars Holm\nVestergade 12\n8000 Aarhus C\n\nHolm ringer."
    out = p.pseudonymise(text).text
    assert out == "[PERSON_1]\n[PERSON_2]\n[ADDRESS_1]\n\n[PERSON_2] ringer."


def test_a_date_without_marks_after_a_name_is_no_phone():
    out = _p().pseudonymise("Møde med Mette Holm 20261014 kl. 10.").text
    assert out == "Møde med [PERSON_1] 20261014 kl. 10."


def test_a_repeated_first_name_that_folds_to_more_letters_is_cut_in_place():
    p = _p(names=["Straß Holm"])
    out = p.pseudonymise("Weiß Straß\nWeiß B Straß\nNørregade 4").text
    assert "Nørregade" not in out and not re.search(r"\]\w", out), out
