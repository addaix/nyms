"""Words that stand beside a person's name without being part of it.

One home for the titles, roles, greetings and labels that the span arithmetic
(:mod:`nyms.spans`) and the pipeline (:mod:`nyms.core`) must not store as a person's name:
stored as a value, such a word would be replaced everywhere in the project from then on
("Our CEO agreed." becoming "Our [PERSON_4] agreed."), and the round trip would no longer be
exact. :data:`BESIDE_NAMES` and :data:`NEVER_SURNAMES` are never a name. :data:`ROLE_WORDS`
are sometimes surnames ("Bo Dommer"), so nothing strips them yet: telling the two apart needs
the text around the name.

Month names and other capitalised words that are also first names (Jan, Maj) are left out
on purpose: rejecting them would leave a real name in clear, which is worse.
"""

NAME_TITLES = ("Mr", "Mrs", "Ms", "Miss", "Mx", "Dr", "Prof", "hr", "fru", "Hr", "Fru")

#: never a name: stored as a value, such a word would be replaced everywhere in the project
#: from then on; stripped from a trimmed piece, and never stored as a leftover name part
BESIDE_NAMES = frozenset(
    w.casefold()
    for w in (*NAME_TITLES, *"Sir Madam Mme Mlle Herr Frau frk".split())
    + tuple("and og und et or eller Dear Kære Hi Hej".split())
)

#: roles, functions and letter labels written beside a name ("Advokat Jane Jensen", "Anne
#: Holm, Partner", "Att.: Hr. Holm"). Some are surnames too ("Jane Judge", "Hr. Dommer"), and
#: some are given names (Dato, Hilsen), so they are not stripped: kept for the context rule
#: that will tell a role from a name.
ROLE_WORDS = tuple(
    (
        "Frk Adv Advokat Advokatfuldmægtig Fuldmægtig Direktør Administrerende Sagsøger "
        "Sagsøgte Klager Indklagede Lejer Udlejer Vidne Dommer Dommerfuldmægtig "
        "Landsdommer Højesteretsdommer Formand Næstformand Sekretær Kasserer Partner "
        "Chef Konsulent Rådgiver Medarbejder CEO CFO CTO COO Director Manager Chairman "
        "Chairwoman Secretary Treasurer Counsel Attorney Lawyer Plaintiff Defendant "
        "Witness Claimant Respondent Att Attn Vedr Vedrørende Mvh Hilsen Emne Dato Subject"
    ).split()
)

#: role words and letter labels that are never names: stripped wherever they stand (not Dato
#: or Hilsen: Dato is a Georgian given name and a Spanish surname; not COO: Coo is a surname)
#: abbreviations that are no one's name in any case (not COO: Coo is a surname; not Tel, Fax:
#: rare surnames): a value a detector stored with one ("Jensen CEO", "Brown Tlf") never makes a
#: lone "CEO" or "Tlf" stand for that person
NOBODYS_NAMES = frozenset({"ceo", "cfo", "cto", "tlf"})

NEVER_SURNAMES = NOBODYS_NAMES | frozenset(
    "att attn vedr vedrørende mvh emne subject".split()
)

#: never a name, wherever it stands: what a trimmed piece loses at its ends
NOT_NAMES = BESIDE_NAMES | NEVER_SURNAMES
