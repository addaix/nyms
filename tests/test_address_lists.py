"""A list of addresses, one on each line: every line is an address of its own."""

import itertools

import pytest

from nyms import Pseudonymiser
from nyms.policy import Policy

STREETS = ("Vestergade 5", "Søndergade 7", "Nørregade 9B", "Lille Torvegade 11, 2. th")
TOWNS = {
    "town": ("4300 Holbæk", "4300 Holbæk", "8000 Aarhus C", "4800 Nykøbing F"),
    "digits": ("4300", "4300", "8000", "4800"),
}


def _hidden(text, policy):
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=getattr(Policy, policy)())
    hidden = p.pseudonymise(text).text
    assert p.reidentify(hidden).text == text
    return hidden


@pytest.mark.parametrize("policy", ["default", "strict"])
@pytest.mark.parametrize("end", ["\n", "\r\n"])
@pytest.mark.parametrize("kind", list(TOWNS))
@pytest.mark.parametrize("n", [2, 3, 4])
def test_each_line_of_a_list_is_an_address(policy, end, kind, n):
    for order in itertools.permutations(range(4), n):
        lines = [f"{STREETS[i]}, {TOWNS[kind][i]}" for i in order]
        hidden = _hidden(end.join(lines), policy).split(end)
        assert len(hidden) == n, (lines, hidden)
        assert all(line.startswith("[ADDRESS_") and line.endswith("]") for line in hidden), (lines, hidden)


@pytest.mark.parametrize("policy", ["default", "strict"])
def test_a_line_below_that_is_no_address_stays(policy):
    hidden = _hidden("Vestergade 5, 4300 Holbæk\nmødet begynder kl. 10", policy)
    assert hidden.endswith("\nmødet begynder kl. 10")


def test_a_district_letter_goes_with_its_town():
    assert _hidden("Bor i 4800 Nykøbing F.", "strict") == "Bor i [POSTCODE_CITY_1]."
