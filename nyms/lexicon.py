"""Words that stand beside a person's name without being part of it.

One home for the titles, roles, greetings and labels that the span arithmetic
(:mod:`nyms.spans`) and the pipeline (:mod:`nyms.core`) must not store as a person's name:
stored as a value, such a word would be replaced everywhere in the project from then on
("Our CEO agreed." becoming "Our [PERSON_4] agreed."), and the round trip would no longer be
exact. Two sets: :data:`BESIDE_NAMES` is never a name; :data:`BESIDE_ROLES` adds role words
that are sometimes surnames, so they are dropped only where the context says they are roles.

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
#: Holm, Partner", "Att.: Hr. Holm"). Some are surnames too ("Jane Judge", "Hr. Dommer"), so
#: they are stripped only where a stronger reading of the same name left them out.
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

#: :data:`BESIDE_NAMES` and the role words: what a trimmed piece loses right beside a winner
#: of the same type
BESIDE_ROLES = BESIDE_NAMES | frozenset(w.casefold() for w in ROLE_WORDS)

#: role words and letter labels that are never surnames: stripped wherever they stand
NEVER_SURNAMES = frozenset(
    "ceo cfo cto coo att attn vedr vedrørende mvh hilsen emne dato subject".split()
)
