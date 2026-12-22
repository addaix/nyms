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
