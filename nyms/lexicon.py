"""Words that stand beside a person's name without being part of it.

One home for the titles, roles, greetings and labels that the span arithmetic
(:mod:`nyms.spans`) and the pipeline (:mod:`nyms.core`) must not store as a person's name:
stored as a value, such a word would be replaced everywhere in the project from then on
("Our CEO agreed." becoming "Our [PERSON_4] agreed."), and the round trip would no longer be
exact. :data:`BESIDE_NAMES` and :data:`NEVER_SURNAMES` are never a name. Role words
("Dommer", "Partner", "Kasserer") are sometimes surnames ("Bo Dommer"), so nothing strips them:
telling the two apart needs the text around the name.

Month names and other capitalised words that are also first names (Jan, Maj) are left out
on purpose: rejecting them would leave a real name in clear, which is worse.
"""

import re

NAME_TITLES = ("Mr", "Mrs", "Ms", "Miss", "Mx", "Dr", "Prof", "hr", "fru", "Hr", "Fru")

#: never a name: stored as a value, such a word would be replaced everywhere in the project
#: from then on; stripped from a trimmed piece, and never stored as a leftover name part
BESIDE_NAMES = frozenset(
    w.casefold()
    for w in (*NAME_TITLES, *"Sir Madam Mme Mlle Herr Frau frk".split())
    + tuple("and og und et or eller Dear Kære Hi Hej".split())
)

#: abbreviations and labels that are no one's name in any case (not COO: Coo is a surname;
#: not Tel, Fax: rare surnames): a value a detector stored with one ("Jensen CEO", "Brown
#: Tlf") never makes a lone "CEO" or "Tlf" stand for that person
NOBODYS_NAMES = frozenset({"ceo", "cfo", "cto", "tlf", "mobil", "telefon"})

#: letter labels that are never a surname, though some are given names elsewhere (not Dato
#: or Hilsen: Dato is a Georgian given name and a Spanish surname): stripped from a trimmed
#: piece wherever they stand
NEVER_SURNAMES = NOBODYS_NAMES | frozenset(
    "att attn vedr vedrørende mvh emne subject".split()
)

#: never a name, wherever it stands: what a trimmed piece loses at its ends
NOT_NAMES = BESIDE_NAMES | NEVER_SURNAMES


def name_words(names) -> frozenset[str]:
    """The words of *names*, casefolded and split at anything not a letter (as a trimmed piece
    is): a name someone declared ("Anne Mobil") outranks this module's lists, so these words
    are taken out of them.

    >>> sorted(name_words(["Anne Mobil", "Ib Ek-Fru"]))
    ['anne', 'ek', 'fru', 'ib', 'mobil']
    """
    return frozenset(w.casefold() for n in names for w in re.findall(r"[^\W\d_]+", n))
