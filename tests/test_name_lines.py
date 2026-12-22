"""A name ends at its line when the line below is something else: a job, a way to reach the
person, a company, another person (nyms#114)."""

import re
import time

import pytest

from nyms import Pseudonymiser
from nyms.detect import bundled_first_names, bundled_surnames, detect
from nyms.lexicon import JOB_WORDS
from nyms.policy import Policy


def _p(policy=None, **kwargs):
    return Pseudonymiser("t", store={}, key=b"k" * 32, policy=policy, **kwargs)


POLICIES = [Policy.default(), Policy.strict(), Policy.narrative()]


@pytest.mark.parametrize("policy", POLICIES, ids=lambda p: p.name)
@pytest.mark.parametrize(
    "below, later",
    [
        ("Advokat", "vores Advokat kom."),
        ("Senior Engineer", "our Engineer came."),
        ("Administrerende direktør", "Administrerende direktør søges."),
        ("Tlf. 23 45 67 89", "Tlf er nede."),
        ("Mail", "Mail er nede."),
    ],
)
def test_a_job_or_contact_line_is_nobody_later(policy, below, later):
    p, text = _p(policy), f"Venlig hilsen\nHans Jensen\n{below}"
    out = p.pseudonymise(text).text
    assert out.startswith("Venlig hilsen\n[PERSON_1]\n" + below.split()[0])
    assert p.reidentify(out).text == text
    assert p.pseudonymise(later).text == later


def test_no_job_word_is_a_name():
    assert not JOB_WORDS & (bundled_first_names() | bundled_surnames())


@pytest.mark.parametrize("policy", POLICIES, ids=lambda p: p.name)
@pytest.mark.parametrize("sep", ["\n", "\n- ", "\r\n", ",\n"])
def test_a_list_of_names_is_a_person_a_line(policy, sep):
    names = ["Hans Jensen", "Ole Madsen", "Anne K. Holm", "Marie de Berg", "Bo Lund"]
    p, text = _p(policy), "Deltagere:" + sep.lstrip(",").rstrip("- ") + sep.join(names)
    out = p.pseudonymise(text).text
    assert re.findall(r"\[PERSON_\d\]", out) == [f"[PERSON_{i}]" for i in range(1, 6)]
    assert not re.search(r"[A-Z][a-z]+", out.removeprefix("Deltagere")), out
    assert p.reidentify(out).text == text


def test_an_unread_line_between_two_names_stays_hidden():
    out = _p().pseudonymise("Mvh.\nAnne Holm\nOlek\nBent Hansen").text
    assert not any(w in out for w in ("Anne", "Olek", "Bent", "Hansen"))


def test_what_stands_below_a_job_line_is_still_read():
    out = _p().pseudonymise("Anne Møller\nAdvokat\nHans\nbor her.").text
    assert out == "[PERSON_1]\nAdvokat\n[PERSON_2]\nbor her."


@pytest.mark.parametrize("name", ["Anne Holm", "Mette K. Lindholm", "Marie af K. Møller"])
@pytest.mark.parametrize("job", ["", "Senior Engineer\n"])
def test_a_person_and_the_company_below_are_two(name, job):
    p, text = _p(), f"Regards,\n{name}\n{job}Acme Byg ApS"
    out = p.pseudonymise(text).text
    assert out == f"Regards,\n[PERSON_1]\n{job}[ORG_1]"
    assert p.reidentify(out).text == text


@pytest.mark.parametrize("below", ["Jensen", "Smed", "Partner", "Olek"])
def test_a_line_that_may_be_the_rest_of_the_name_stays_with_it(below):
    p, text = _p(), f"Mvh.\nPeter Holm\n{below}"
    out = p.pseudonymise(text).text
    assert below not in out and p.reidentify(out).text == text


def test_a_name_the_caller_gives_is_never_cut():
    p = _p(names=["Anne Holm Advokat"])
    out = p.pseudonymise("Mvh.\nAnne Holm\nAdvokat").text
    assert "Advokat" not in out


def test_many_lines_take_linear_time():
    def seconds(n):
        lines = "Hans Jensen\nAdvokat\nTlf. 23 45 67 89\nOle Madsen\nAcme Byg ApS\n" * n
        start = time.perf_counter()
        detect(lines)
        return time.perf_counter() - start

    seconds(50)
    assert seconds(1600) < 12 * seconds(400) + 0.5


@pytest.mark.parametrize("tail", [", formand", " 23 45 67 89", ": til stede", ". Han kom."])
def test_a_name_that_opens_the_next_line_is_another_person(tail):
    p, text = _p(), f"Anne-Marie Holm Berg\nIb Dahl{tail}\nIb Dahl"
    out = p.pseudonymise(text).text
    assert out.startswith("[PERSON_1]\n[PERSON_2]") and out.endswith("\n[PERSON_2]")
    assert p.reidentify(out).text == text


@pytest.mark.parametrize("label", ["Tlf.", "Telefon", "Mobil:", "CVR"])
def test_a_label_after_a_name_on_its_line_is_no_part_of_it(label):
    p, number = _p(), "10150817" if label == "CVR" else "23456789"
    out = p.pseudonymise(f"Jan Jensen\t{label} {number}\nJensens bil.").text
    assert out.startswith("[PERSON_1]\t") and out.endswith("\n[PERSON_1]s bil.")
    assert number not in out


@pytest.mark.parametrize("policy", POLICIES, ids=lambda p: p.name)
@pytest.mark.parametrize(
    "text",
    [
        "Hans Jensen, Ole Madsen\nAdvokat",
        "Hans Jensen, Ole Madsen\nAnne Holm, Bo Lund\nKaren Berg, Lars Dahl",
        "Hans Jensen;Ole Madsen\nAnne Holm;Bo Lund\nKaren Berg;Lars Dahl",
        "Hans Jensen, Vestergade 12, Ole Madsen\nTlf. 23 45 67 89",
        "Dear Peter\nO'Brien\nWilliam Christensen\nHansen & Young Ltd har skrevet.",
        "Mvh\nAnne Holm\nHans Jensen\nOlsen Byg ApS",
    ],
)
def test_every_name_above_another_line_is_hidden(policy, text):
    p = _p(policy)
    out = p.pseudonymise(text).text
    people = "Hans Ole Madsen Anne Bo Lund Karen Berg Lars Dahl Peter Brien William Christensen"
    assert not [w for w in people.split() if re.search(rf"\b{w}\b", out)]
    assert p.reidentify(out).text == text


@pytest.mark.parametrize(
    "name",
    [
        "Hans Christian\nAnders Berg",
        "Mary Elizabeth\nScott Taylor",
        "Anne K.\nMarie Holm",
        "Anne Sofie\nMarie Jensen",
    ],
)
def test_a_name_wrapped_after_its_first_names_is_one_person(name):
    p, text = _p(), f"Vi talte med {name}, formand."
    out = p.pseudonymise(text).text
    assert out == "Vi talte med [PERSON_1], formand." and p.reidentify(out).text == text


@pytest.mark.parametrize(
    "said, below",
    [
        ("Hans Jensen Advokat kom.", "Advokat"),
        ("Hans Jensen Senior ringer.", "Senior Engineer"),
        ("Hans Thomas Direktør kom.", "Direktør"),
        ("Hans Jensen Advokat\nVestergade 12\n8000 Aarhus C", "Advokat"),
        ("Hans Jensen Direktør DK 10150817", "Direktør"),
        ("Hans Jensen Mail\nVestergade 12", "Mail"),
        ("Hans Jensen Mail: a@example.org", "Mail"),
    ],
)
def test_a_job_read_with_one_name_is_not_that_person_later(said, below):
    p, text = _p(), f"Mvh\nOle Madsen\n{below}"
    p.pseudonymise(said)
    out = p.pseudonymise(text).text
    assert out == f"Mvh\n[PERSON_2]\n{below}" and p.reidentify(out).text == text


@pytest.mark.parametrize("name", ["Hans\nJensen", "Hr. Jensen", "Hans", "Anne K."])
def test_job_lines_end_a_short_name_too(name):
    p, text = _p(), f"Mvh\n{name}\nAdvokat\nFormand\n\nKonsulent"
    out = p.pseudonymise(text).text
    assert out.endswith("[PERSON_1]\nAdvokat\nFormand\n\nKonsulent")
    assert p.reidentify(out).text == text


def test_a_number_at_a_line_end_takes_no_company_or_name_as_its_town():
    p, text = _p(), "Postboks 4711\nAcme Ltd\nHans Jensen\nHans Jensen ringer."
    out = p.pseudonymise(text).text
    assert out == "Postboks 4711\n[ORG_1]\n[PERSON_1]\n[PERSON_1] ringer."
    assert p.reidentify(out).text == text


@pytest.mark.parametrize("company", ["Nordisk Byggeri Consulting ApS", "Acme ApS"])
def test_a_company_below_an_address_leaves_it_its_house_number(company):
    p, text = _p(), f"Mette Holm\nVestergade 47, 4300 Holbæk\n{company}\nHej"
    out = p.pseudonymise(text).text
    assert "47" not in out and "Holbæk" not in out and "Acme" not in out and "Byggeri" not in out
    assert p.reidentify(out).text == text


def test_jobs_beside_names_in_a_list_are_nobody():
    p = _p()
    text = "Til stede: Hans Thomas Direktør, Ole Madsen Direktør og Anne Holm Konsulent"
    out = p.pseudonymise(text).text
    assert p.reidentify(out).text == text and "Madsen" not in out


@pytest.mark.parametrize("name", ["Maria Garcia Sales", "Neymar Santos Junior"])
def test_a_surname_that_is_also_a_job_word_stays_with_its_name(name):
    out = _p(Policy.strict()).pseudonymise(f"{name} ringede i går.").text
    assert out == "[PERSON_1] ringede i går."


def test_a_job_word_in_a_name_the_caller_gives_is_that_person():
    out = _p(names=["Olga Direktør"]).pseudonymise("Olga Direktør kom. Direktør ringer.").text
    assert out == "[PERSON_1] kom. [PERSON_1] ringer."


@pytest.mark.parametrize(
    "text",
    [
        "Jens Dahl Advokat\nJames von Lindholm\tDirektør, Tlf. 22 77 95 96",
        "Jens Dahl Advokat\nOle Madsen Direktør\nAnne Holm Konsulent",
        "Jens Dahl\nOle Madsen Direktør\nAnne Holm, Konsulent",
    ],
)
def test_a_list_of_people_with_their_jobs_is_one_person_a_line(text):
    p = _p()
    out = p.pseudonymise(text).text
    lines = out.split("\n")
    assert [re.findall(r"PERSON_\d", line) for line in lines] == [
        [f"PERSON_{i + 1}"] for i in range(len(lines))
    ]
    assert p.reidentify(out).text == text


@pytest.mark.parametrize("policy", POLICIES, ids=lambda p: p.name)
@pytest.mark.parametrize(
    "name", ["EMMA HOLM JENSEN", "Emma Holm", "Emma Holm Jensen", "CHRISTIAN HOLM-JENSEN"]
)
@pytest.mark.parametrize("below", ["", " FORMAND 120955-5696", "\nAdvokat", ", MOBIL: 47994299"])
def test_a_town_above_a_name_leaves_the_name_whole(policy, name, below):
    p, text = _p(policy), f"4300 HOLBÆK\n{name}{below}"
    out = p.pseudonymise(text).text
    assert not any(w in out for w in name.split()) and p.reidentify(out).text == text


@pytest.mark.parametrize("greeting", ["Kære", "Dear", "Hej", "Mvh", "Direktør"])
@pytest.mark.parametrize("name", ["Anne Mette Møller", "Karen Lund Berg"])
def test_a_town_above_a_greeting_leaves_the_name_whole(greeting, name):
    p, text = _p(), f"4300 Holbæk\n{greeting} {name}\nVestergade 12"
    out = p.pseudonymise(text).text
    assert not any(w in out for w in name.split()) and p.reidentify(out).text == text


@pytest.mark.parametrize("surname", ["Sales", "Junior", "Engineer", "Chief"])
def test_a_surname_that_is_also_a_job_word_is_hidden_alone_too(surname):
    out = _p().pseudonymise(f"Mr Paul {surname} called. I told {surname} to wait.").text
    assert out == "Mr [PERSON_1] called. I told [PERSON_1] to wait."


def test_a_first_name_no_list_has_stays_hidden_with_the_town_above_it():
    out = _p(Policy.strict()).pseudonymise("4300 Holbæk\nFatima Louise Lund Bødker").text
    assert not any(w in out for w in ("Fatima", "Louise", "Lund", "Bødker"))
