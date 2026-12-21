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


def _phrases(listing: str) -> frozenset[str]:
    """The ``|``-separated phrases of *listing*, blanks collapsed, casefolded."""
    return frozenset(
        " ".join(p.split()).casefold() for p in listing.split("|") if p.strip()
    )


#: Labels only a person's name follows ("Navn: Zerlinda Markovitz", a "Deltagere:" list): a
#: name alone on its line after one is a name (nyms#106). Not the labels that often take an
#: organisation (From, Til, Kunde, Client, Owner, Udlejer, Signed, Applicant, Chair, Author,
#: Prepared by): a firm stored as a
#: person spreads through the project. Lower case, blanks collapsed; the colon is not part
#: of it.
PERSON_LABELS = _phrases(
    """
    navn|fulde navn|fornavn|efternavn|fornavn og efternavn|navn og adresse|kontaktperson|
    deltagere|deltager|til stede|tilstede|fraværende|afbud|referent|mødeleder|ordstyrer|
    underskrevet af|sagsbehandler|vidne|vidner|
    pårørende|nærmeste pårørende|ægtefælle|værge|patientens navn|
    name|full name|first name|last name|surname|given name|name and address|contact person|
    attendees|attendee|participants|participant|apologies|signed by|caseworker|witness|
    witnesses|next of kin|spouse|guardian|
    patient name
    """
)

#: Closing lines a sender's name follows ("Med venlig hilsen" then the name on the next line,
#: or on the same one after a comma or a stop): that name is a name (nyms#106). Lower case,
#: compared casefolded with a trailing comma or stop dropped.
SIGN_OFFS = _phrases(
    """
    med venlig hilsen|venlig hilsen|venlige hilsner|med venlige hilsner|de bedste hilsner|
    bedste hilsner|bedste hilsen|mange hilsner|kærlig hilsen|kærlige hilsner|hilsen|hilsner|
    mvh|vh|kh|tak|mange tak|best regards|kind regards|warm regards|warmest regards|regards|
    best wishes|sincerely|yours sincerely|sincerely yours|yours faithfully|yours truly|
    cheers|best|thanks|thank you|many thanks|cordialement|bien cordialement
    """
)

#: Job titles a list under a person label may hold instead of names ("Attendees:\nSales
#: Director"): a line with one is no name. Not the titles that are also surnames (Leder,
#: Chef, Partner, Kasserer, Dommer).
ROLE_TITLES = frozenset(
    """
    director directors lead manager owner officer head chief president secretary assistant
    coordinator consultant engineer developer designer analyst specialist advisor adviser
    associate intern representative administrator supervisor executive founder
    direktør direktøren konsulent sekretær formand næstformand rådgiver medlem medlemmer
    koordinator udvikler ingeniør praktikant repræsentant
    """.split()
)

#: What a signature puts on the line under the name, never a name alone ("Lawyer",
#: "Senior Partner", "Advokat"): professions and grades, with :data:`ROLE_TITLES`.
SIGNATURE_LINE_WORDS = frozenset(
    """
    senior junior partner partners principal lawyer attorney counsel solicitor barrister
    paralegal accountant auditor doctor nurse professor teacher architect editor journalist
    advokat advokaten advokatfuldmægtig jurist revisor læge overlæge sygeplejerske lærer
    arkitekt redaktør journalist ejer indehaver partneren
    """.split()
)

#: What a form writes where no name is given ("Name: Not Applicable", "Navn: Ikke Oplyst")
NOT_GIVEN = _phrases(
    """
    not applicable|not available|not given|not provided|not known|unknown|none|see below|
    see above|ikke oplyst|ikke relevant|ikke angivet|ukendt|ingen|se nedenfor|se ovenfor|
    first last|first name last name|full name|your name|name surname|john doe|jane doe|
    fornavn efternavn|fornavn mellemnavn efternavn|fulde navn|dit navn|navn efternavn
    """
)

#: A first word that makes the phrase no name ("Name: Not Required", "Deltagere: Hele
#: Bestyrelsen", "Navn: Ikke Udfyldt")
NOT_A_NAME_START = frozenset(
    "not no none any all every each ikke ingen intet alle hele hver enhver".split()
)

#: Word endings of a team, a body or a firm ("Kundeservice Teamet", "Økonomi Afdelingen",
#: "Acme Holdings", "Board Meeting"): a phrase with one is no person
ORGANISATION_ENDINGS = tuple(
    """
    team teamet teams afdeling afdelingen department dept service services office kontor
    kontoret sekretariat sekretariatet gruppe gruppen group board bestyrelse bestyrelsen
    udvalg udvalget committee forening foreningen selskab selskabet holding holdings
    meeting møde mødet
    """.split()
)

#: Sign-offs that are also ordinary words ("Thanks. Action Items"): with the name on the same
#: line they sign off only with a comma or "!" after them
COMMA_SIGN_OFFS = frozenset("best thanks tak cheers regards hilsen hilsner".split())
#: Sign-offs that need a comma or "!" even above the name ("Best\nPractice Guide"); the
#: others need none there, as Danish writes "Hilsen" then the name
PUNCTUATED_SIGN_OFFS = frozenset({"best"})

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
