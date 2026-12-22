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

CONJUNCTIONS = frozenset("and og und et or eller".split())

#: never a name: stored as a value, such a word would be replaced everywhere in the project
#: from then on; stripped from a trimmed piece, and never stored as a leftover name part
BESIDE_NAMES = frozenset(
    w.casefold()
    for w in (*NAME_TITLES, *"Sir Madam Mme Mlle Herr Frau frk".split())
    + (*CONJUNCTIONS, *"Dear Kære Hi Hej".split())
)

#: the small words that are no one's name in lower case either (not "per", "to", "om", "ved":
#: given names, some of them among the commonest)
BESIDE_VALUES_AND_NAMES = frozenset("hos den fra kl til from until since".split())

#: small words written beside a date or an amount, in lower case ("hos", "den", "from"): a
#: model's span that holds one and a value already moved says nothing more than that value,
#: unless it was read as a person (:data:`BESIDE_VALUES_AND_NAMES`)
BESIDE_VALUES = BESIDE_VALUES_AND_NAMES | frozenset(
    "d i på om ved for med af pr ca inden efter siden "
    "on at the of by to in till before after about per".split()
)

#: abbreviations and labels that are no one's name in any case (not COO: Coo is a surname;
#: not Tel, Fax: rare surnames): a value a detector stored with one ("Jensen CEO", "Brown
#: Tlf") never makes a lone "CEO" or "Tlf" stand for that person
NOBODYS_NAMES = frozenset({"ceo", "cfo", "cto", "tlf", "mobil", "telefon"})

#: capitalised words that stand before a surname and are no one's given name: a trade, a
#: place, a family, a relative, a profession ("Bager Jensen", "Hotel Christiansen", "Familien
#: Jensen", "Overlæge Nielsen"). Kept out of the name, as a title is, so only the surname is
#: replaced and the word never stands for the person in a later document (nyms#108). Never a
#: word that is also a given name (a test checks the bundled lists), nor a common surname
#: (Major, Judge, Baker, Smith, Butcher, Constable, Villa, Pastor). A rarer surname here
#: (Smed, Bager, Fisker) that opens a two-part surname with no given name before it stays
#: outside the name: the trade-off nyms#108 chose. Lower case, compared casefolded.
NOT_GIVEN_NAMES = frozenset(
    """
    bager bageren slagter slagteren smed smeden tømrer murer maler købmand købmanden
    frisør frisøren skrædder gartner gartneren landmand gårdejer fisker fiskeren mekaniker
    grosserer vognmand hotel kro kroen restaurant café cafe bageri gården gård
    familien familie familierne overlæge læge lægen doktor tandlæge dyrlæge sygeplejerske
    jordemoder præst præsten provst biskop lektor adjunkt rektor skoleinspektør
    kaptajn oberst løjtnant onkel tante moster faster morbror farbror mormor farmor morfar
    farfar bedstemor bedstefar oldemor oldefar nabo naboen fætter kusine enkefru konsul
    borgmester hotel family families uncle aunt auntie grandma grandpa granny
    grandmother grandfather doctor nurse reverend chef captain colonel sergeant
    lieutenant detective inspector officer
    """.split()
)

#: first words of a field label whose later words may be lower case ("Sent from:", "Mobile
#: phone:", "Cpr-nr.:"): a name wrapped onto the next line stops before such a line, as
#: before "Subject:" (nyms#87). Only known first words: "Holm sagde:" is a surname wrapped
#: into prose, and a shape rule cannot tell the two apart. Never a word that is also a name
#: (Case, Date, Dato, Reg). Lower case, compared casefolded.
LABEL_HEADS = frozenset(
    """
    sent sendt mobile mobil phone tlf telefon e-mail email mail subject
    emne vedr re fwd address adresse cpr cpr-nr cvr cvr-nr kontonr account web website
    homepage sag sagsnr journal journalnr ref reference attachment attachments bilag
    note bemærk received modtaget reply svar private privat work arbejde direct direkte
    """.split()
)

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


#: Pronouns and indefinites, English and Danish ("I" is also the Danish plural you). Left out
#: because they are also names (a name left in clear is a leak, a pronoun replaced is only
#: noise): han, ham, man, min, mine, din, dine, sin, sine, sig, sit, de, den, vi, hun, an, du,
#: my, he, she, her, you (He, She, You, Sit and Her are Chinese and Hmong surnames); some come
#: back in lower case through :data:`PERSON_LOWER_CASE_STOP_WORDS`.
PRONOUNS = frozenset(
    (
        "i me myself your yours yourself yourselves him his himself hers "
        "herself we us our ours ourselves they them their theirs themselves it its "
        "everyone everybody someone somebody anyone anybody nobody who whom "
        "jeg mig mit dig dit hende hendes os vores jer jeres dem deres "
        "alle nogen ingen enhver"
    ).split()
)

#: Generic role nouns of forms and letters ("Customer", "IT manager", "Kunden"). Left out
#: because they are also surnames: partner, dommer, klager, kunde, leder, chef, guest, owner,
#: person, sender.
ROLE_NOUNS = frozenset(
    (
        "customer customers client clients employee employees staff user users manager "
        "managers admin administrator team colleague colleagues member members applicant "
        "applicants patient patients tenant landlord recipient name support "
        "department people visitor visitors "
        "kunden kunder kunderne medarbejder medarbejderen medarbejdere medarbejderne ansat "
        "ansatte bruger brugeren brugere brugerne lederen chefen kollega kollegaen kolleger "
        "kollegaer navn navnet afsender afsenderen modtager modtageren"
    ).split()
)

#: A line made only of these words, under a name, says what the person does ("Advokat",
#: "Senior Project Manager"): never part of the name (nyms#114). No word that is also a name
#: (a test checks the bundled lists), so none of partner, leder, smed, major.
JOB_WORDS = frozenset(
    (
        "advokat advokatfuldmægtig advokatsekretær administrerende direktør vicedirektør "
        "konsulent chefkonsulent specialkonsulent projektleder afdelingsleder teamleder "
        "kontorchef økonomichef salgschef personalechef sekretær sagsbehandler "
        "fuldmægtig formand næstformand kasserer bogholder revisor ingeniør arkitekt "
        "journalist lawyer solicitor barrister attorney director consultant engineer "
        "secretary chairman chairwoman chairperson accountant paralegal architect analyst "
        "officer executive assistant manager senior junior managing deputy project sales "
        "legal financial chief associate ceo cfo cto"
    ).split()
)

#: A line made only of these words, under a name, says what the person does ("Advokat",
#: "Senior Project Manager"): never part of the name (nyms#114). No word that is also a name
#: (a test checks the bundled lists), so none of partner, leder, smed, major.
JOB_WORDS = frozenset(
    (
        "advokat advokatfuldmægtig advokatsekretær administrerende direktør vicedirektør "
        "konsulent chefkonsulent specialkonsulent projektleder afdelingsleder teamleder "
        "kontorchef økonomichef salgschef personalechef sekretær sagsbehandler "
        "fuldmægtig formand næstformand kasserer bogholder revisor ingeniør arkitekt "
        "journalist lawyer solicitor barrister attorney director consultant engineer "
        "secretary chairman chairwoman chairperson accountant paralegal architect analyst "
        "officer executive assistant manager senior junior managing deputy project sales "
        "legal financial chief associate ceo cfo cto"
    ).split()
)

#: What a cell beside a name says of the person ("Anne  Ja", "Peter  Betalt"): never the
#: surname a wide gap is read over for.
STATUS_WORDS = frozenset(
    (
        "ja nej måske ok betalt ubetalt mangler syg rask ferie fri barsel orlov fravær mødt "
        "udeblevet afbud tilmeldt frameldt godkendt afvist færdig åben lukket salg køb løn "
        "drift lager yes maybe paid unpaid due sick leave holiday absent present attended "
        "approved rejected done pending open closed sales finance active inactive"
    ).split()
)

#: What a model takes for a person though it names no one (nyms#77, measured in
#: docs/research/gliner-measured-2026-12-10.md): a PERSON span made only of these words is
#: dropped by :class:`nyms.span_detect.GlinerDetector`. Joining words come with them
#: ("Sir or Madam", "the customer"), though never alone (``Or`` is a given name); not the titles
#: of :data:`BESIDE_NAMES`, some of which are surnames (Herr).
JOINING_WORDS = frozenset("the a and or og eller det en et".split())
PERSON_STOP_WORDS = (
    PRONOUNS | ROLE_NOUNS | JOINING_WORDS | frozenset("sir madam kære".split())
)

#: Pronouns that are also names, so not in :data:`PRONOUNS`: a model's PERSON span made only
#: of these, written in lower case, is noise (nyms#98). "you" and "her" in running text are
#: pronouns; "You" and "Her" may be surnames and are kept (fail closed). Each word here is
#: a surname or a name abroad (He, She, Her, You, Du, Sin, Sit, De, Hun, Din, Ham) that
#: hardly stands alone in lower case. Left off, because lower-case chat names people with
#: them or their short forms ("hej hans", "hi min", "hej sine": the reviews of nyms#79 and
#: nyms#111): han, hans, vi, man, min, an, sine, dine, my, mine, sig, den.
PERSON_LOWER_CASE_STOP_WORDS = frozenset(
    "he she her you ham sit sin din de hun du".split()
)


def fold_apostrophes(text: str) -> str:
    """*text* with the typographic apostrophe, which word processors put in for the typed
    one, as the typed one: "O\u2019Brien" and "O'Brien" are one name.

    >>> fold_apostrophes("O\u2019Brien")
    "O'Brien"
    """
    return text.replace("\u2019", "'")
