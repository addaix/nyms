"""Words that stand beside a person's name without being part of it.

One home for the titles, roles, greetings and labels that the span arithmetic
(:mod:`nyms.spans`) and the pipeline (:mod:`nyms.core`) must never store as a person's
name: stored as a value, such a word would be replaced everywhere in the project from then
on ("Our CEO agreed." becoming "Our [PERSON_4] agreed."), and the round trip would no
longer be exact.

Month names and other capitalised words that are also first names (Jan, Maj) are left out
on purpose: rejecting them would leave a real name in clear, which is worse.
"""

NAME_TITLES = ("Mr", "Mrs", "Ms", "Miss", "Mx", "Dr", "Prof", "hr", "fru", "Hr", "Fru")

#: roles and functions written before or after a name ("Advokat Jane Jensen", "Anne Holm,
#: Partner"); the Danish ones are the title words of :data:`nyms.detect._TITLES` too
ROLE_WORDS = tuple(
    (
        "Frk Adv Advokat Advokatfuldmægtig Fuldmægtig Direktør Administrerende Sagsøger "
        "Sagsøgte Klager Indklagede Lejer Udlejer Vidne Dommer Dommerfuldmægtig "
        "Landsdommer Højesteretsdommer Formand Næstformand Sekretær Kasserer Partner "
        "Chef Konsulent Rådgiver Medarbejder CEO CFO CTO COO Director Manager Chairman "
        "Chairwoman Secretary Treasurer Counsel Attorney Lawyer Judge Plaintiff "
        "Defendant Witness Claimant Respondent"
    ).split()
)

#: greetings, conjunctions and letter labels that open or close a line around a name
LABEL_WORDS = tuple(
    (
        "and og und et or eller Dear Kære Hi Hej Att Attn Vedr Vedrørende Mvh Hilsen Re "
        "Subject Emne Dato Date Gl"
    ).split()
)

#: casefolded: what :mod:`nyms.spans` strips from a trimmed piece and never keeps alone,
#: and what :mod:`nyms.core` never stores as a leftover name part
BESIDE_NAMES = frozenset(
    w.casefold()
    for w in (
        *NAME_TITLES,
        *"Sir Madam Mme Mlle Herr Frau frk".split(),
        *ROLE_WORDS,
        *LABEL_WORDS,
    )
)
