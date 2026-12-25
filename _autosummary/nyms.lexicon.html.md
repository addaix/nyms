# nyms.lexicon

Words that stand beside a person’s name without being part of it.

One home for the titles, roles, greetings and labels that the span arithmetic
([`nyms.spans`](nyms.spans.html.md#module-nyms.spans)) and the pipeline ([`nyms.core`](nyms.core.html.md#module-nyms.core)) must not store as a person’s name:
stored as a value, such a word would be replaced everywhere in the project from then on
(“Our CEO agreed.” becoming “Our [PERSON_4] agreed.”), and the round trip would no longer be
exact. [`BESIDE_NAMES`](#nyms.lexicon.BESIDE_NAMES) and [`NEVER_SURNAMES`](#nyms.lexicon.NEVER_SURNAMES) are never a name. Role words
(“Dommer”, “Partner”, “Kasserer”) are sometimes surnames (“Bo Dommer”), so nothing strips them:
telling the two apart needs the text around the name.

Month names and other capitalised words that are also first names (Jan, Maj) are left out
on purpose: rejecting them would leave a real name in clear, which is worse.

### Module Attributes

| [`BESIDE_NAMES`](#nyms.lexicon.BESIDE_NAMES)                 | stored as a value, such a word would be replaced everywhere in the project from then on; stripped from a trimmed piece, and never stored as a leftover name part                                                                                                                                  |
|-------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`BESIDE_VALUES_AND_NAMES`](#nyms.lexicon.BESIDE_VALUES_AND_NAMES)      | the small words that are no one's name in lower case either (not "per", "to", "om", "ved": given names, some of them among the commonest)                                                                                                                                                         |
| [`BESIDE_VALUES`](#nyms.lexicon.BESIDE_VALUES)                | a model's span that holds one and a value already moved says nothing more than that value, unless it was read as a person ([`BESIDE_VALUES_AND_NAMES`](#nyms.lexicon.BESIDE_VALUES_AND_NAMES))                                                                                              |
| [`NOBODYS_NAMES`](#nyms.lexicon.NOBODYS_NAMES)                | Coo is a surname; not Tel, Fax: rare surnames): a value a detector stored with one ("Jensen CEO", "Brown Tlf") never makes a lone "CEO" or "Tlf" stand for that person                                                                                                                            |
| [`NOT_GIVEN_NAMES`](#nyms.lexicon.NOT_GIVEN_NAMES)              | a trade, a place, a family, a relative, a profession ("Bager Jensen", "Hotel Christiansen", "Familien Jensen", "Overlæge Nielsen").                                                                                                                                                               |
| [`LABEL_HEADS`](#nyms.lexicon.LABEL_HEADS)                  | ", "Mobile phone:", "Cpr-nr.:"): a name wrapped onto the next line stops before such a line, as before "Subject:" (nyms#87).                                                                                                                                                                      |
| [`NEVER_SURNAMES`](#nyms.lexicon.NEVER_SURNAMES)               | letter labels that are never a surname, though some are given names elsewhere (not Dato or Hilsen: Dato is a Georgian given name and a Spanish surname): stripped from a trimmed piece wherever they stand                                                                                        |
| [`PARTICLES`](#nyms.lexicon.PARTICLES)                    | What stands before a surname in small letters ("Mette von Lund"), never a name alone.                                                                                                                                                                                                             |
| [`MONTHS_AS_NAMES`](#nyms.lexicon.MONTHS_AS_NAMES)              | a name only with a surname after them.                                                                                                                                                                                                                                                            |
| [`NOT_NAMES`](#nyms.lexicon.NOT_NAMES)                    | what a trimmed piece loses at its ends                                                                                                                                                                                                                                                            |
| [`PRONOUNS`](#nyms.lexicon.PRONOUNS)                     | Pronouns and indefinites, English and Danish ("I" is also the Danish plural you).                                                                                                                                                                                                                 |
| [`ROLE_NOUNS`](#nyms.lexicon.ROLE_NOUNS)                   | Generic role nouns of forms and letters ("Customer", "IT manager", "Kunden").                                                                                                                                                                                                                     |
| [`JOB_WORDS`](#nyms.lexicon.JOB_WORDS)                    | A line made only of these words, under a name, says what the person does ("Advokat", "Senior Project Manager"): never part of the name (nyms#114).                                                                                                                                                |
| [`SURNAME_JOB_WORDS`](#nyms.lexicon.SURNAME_JOB_WORDS)            | Job words that end a real name now and then ("Maria Garcia Sales", "Neymar Santos Junior"): after a name on its line they stay with it.                                                                                                                                                           |
| [`ROLE_SURNAMES`](#nyms.lexicon.ROLE_SURNAMES)                | a job only after a name that already ends in a common surname ("Ole Holm Jensen Partner").                                                                                                                                                                                                        |
| [`NOBODYS_COMPONENTS`](#nyms.lexicon.NOBODYS_COMPONENTS)           | "Advokat" is not "Hans Jensen Advokat" (nyms#114).                                                                                                                                                                                                                                                |
| [`STATUS_WORDS`](#nyms.lexicon.STATUS_WORDS)                 | never the surname a wide gap is read over for.                                                                                                                                                                                                                                                    |
| [`JOINING_WORDS`](#nyms.lexicon.JOINING_WORDS)                | What a model takes for a person though it names no one (nyms#77, measured in docs/research/gliner-measured-2026-12-10.md): a PERSON span made only of these words is dropped by [`nyms.span_detect.GlinerDetector`](nyms.span_detect.html.md#nyms.span_detect.GlinerDetector). |
| [`PERSON_LOWER_CASE_STOP_WORDS`](#nyms.lexicon.PERSON_LOWER_CASE_STOP_WORDS) | a model's PERSON span made only of these, written in lower case, is noise (nyms#98).                                                                                                                                                                                                              |
| [`LABELLED_NAME_DETECTOR`](#nyms.lexicon.LABELLED_NAME_DETECTOR)       | The name of the detector in [`nyms.labelled`](nyms.labelled.html.md#module-nyms.labelled).                                                                                                                                                                                  |
| [`LISTED_SURNAME_DETECTOR`](#nyms.lexicon.LISTED_SURNAME_DETECTOR)      | The detector of a common surname alone (`nyms.detect._listed_surname()`).                                                                                                                                                                                                                         |
| [`PEOPLE_LABELS`](#nyms.lexicon.PEOPLE_LABELS)                | Labels a list of people follows.                                                                                                                                                                                                                                                                  |
| [`PERSON_LABELS`](#nyms.lexicon.PERSON_LABELS)                | Labels only a person follows (nyms#106).                                                                                                                                                                                                                                                          |
| [`SIGN_OFFS`](#nyms.lexicon.SIGN_OFFS)                    | Closing lines a sender's name follows, on the next line or after them.                                                                                                                                                                                                                            |
| [`WORDY_SIGN_OFFS`](#nyms.lexicon.WORDY_SIGN_OFFS)              | with the name on the same line, only before a comma or "!".                                                                                                                                                                                                                                       |
| [`ORGANISATION_ENDINGS`](#nyms.lexicon.ORGANISATION_ENDINGS)         | Word endings of a team, a body or a firm ("Kundeservice Teamet", "Acme Holdings").                                                                                                                                                                                                                |
| [`ASSOCIATION_ENDINGS`](#nyms.lexicon.ASSOCIATION_ENDINGS)          | Word endings of an association's name in the definite form ("Boligforeningen Fremtiden", "Grundejerlauget Solbakken"), beside those: a name on a line that opens with one is no person.                                                                                                           |
| [`FORM_WORDS`](#nyms.lexicon.FORM_WORDS)                   | Ikke oplyst", "Signed by: Both Parties"), or a line under a sign-off ("See Attached"), written by hand for nyms.                                                                                                                                                                                  |

### Functions

| [`fold_apostrophes`](#nyms.lexicon.fold_apostrophes)(text)   | *text* with the typographic apostrophe, which word processors put in for the typed one, as the typed one: "O’Brien" and "O'Brien" are one name.                                                         |
|---------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`name_words`](#nyms.lexicon.name_words)(names)        | The words of *names*, casefolded and split at anything not a letter (as a trimmed piece is): a name someone declared ("Anne Mobil") outranks this module's lists, so these words are taken out of them. |

### nyms.lexicon.ASSOCIATION_ENDINGS *= ('team', 'teamet', 'teams', 'afdeling', 'afdelingen', 'department', 'dept', 'service', 'services', 'office', 'kontor', 'kontoret', 'sekretariat', 'sekretariatet', 'gruppe', 'gruppen', 'group', 'board', 'bestyrelse', 'bestyrelsen', 'udvalg', 'udvalget', 'committee', 'forening', 'foreningen', 'selskab', 'selskabet', 'holding', 'holdings', 'meeting', 'møde', 'mødet', 'solutions', 'ledelse', 'ledelsen', 'bogholderi', 'praksis', 'ordfører', 'vejleder', 'leder', 'chef', 'lauget', 'klubben', 'skolen', 'kirken', 'banken', 'fonden', 'rådet', 'nævnet', 'huset', 'menigheden')*

Word endings of an association’s name in the definite form (“Boligforeningen Fremtiden”,
“Grundejerlauget Solbakken”), beside those: a name on a line that opens with one is no person.

### nyms.lexicon.BESIDE_NAMES *= frozenset({'and', 'dear', 'dr', 'eller', 'et', 'frau', 'frk', 'fru', 'hej', 'herr', 'hi', 'hr', 'kære', 'madam', 'miss', 'mlle', 'mme', 'mr', 'mrs', 'ms', 'mx', 'og', 'or', 'prof', 'sir', 'und'})*

stored as a value, such a word would be replaced everywhere in the project
from then on; stripped from a trimmed piece, and never stored as a leftover name part

* **Type:**
  never a name

### nyms.lexicon.BESIDE_VALUES *= frozenset({'about', 'af', 'after', 'at', 'before', 'by', 'ca', 'd', 'den', 'efter', 'for', 'fra', 'from', 'hos', 'i', 'in', 'inden', 'kl', 'med', 'of', 'om', 'on', 'per', 'pr', 'på', 'siden', 'since', 'the', 'til', 'till', 'to', 'until', 'ved'})*

a
model’s span that holds one and a value already moved says nothing more than that value,
unless it was read as a person ([`BESIDE_VALUES_AND_NAMES`](#nyms.lexicon.BESIDE_VALUES_AND_NAMES))

* **Type:**
  small words written beside a date or an amount, in lower case (”hos”, ”den”, ”from”)

### nyms.lexicon.BESIDE_VALUES_AND_NAMES *= frozenset({'den', 'fra', 'from', 'hos', 'kl', 'since', 'til', 'until'})*

the small words that are no one’s name in lower case either (not “per”, “to”, “om”, “ved”:
given names, some of them among the commonest)

### nyms.lexicon.FORM_WORDS *= frozenset({'above', 'action', 'actions', 'address', 'administrator', 'adresse', 'adviser', 'advisor', 'advokaten', 'afklaring', 'agenda', 'all', 'alle', 'anden', 'andre', 'angives', 'angivet', 'anonym', 'anonymous', 'anonymt', 'any', 'applicable', 'assistant', 'attached', 'auditor', 'available', 'baby', 'barn', 'barnet', 'begge', 'bekræftet', 'below', 'bemærkning', 'bemærkninger', 'besked', 'beskyttede', 'beskyttet', 'block', 'blokbogstaver', 'board', 'both', 'boy', 'budget', 'by', 'call', 'capital', 'child', 'christmas', 'city', 'client', 'company', 'concern', 'confirmed', 'contact', 'coordinator', 'counsel', 'country', 'cross', 'customer', 'daglig', 'dagsorden', 'debitor', 'der', 'deres', 'designer', 'developer', 'din', 'direct', 'director', 'directors', 'direkte', 'direktøren', 'dit', 'diverse', 'doctor', 'doe', 'draft', 'dreng', 'drift', 'each', 'easter', 'editor', 'efternavn', 'either', 'ejer', 'ejeren', 'eksempel', 'email', 'emne', 'employed', 'employee', 'employer', 'enclosed', 'endelig', 'enhver', 'every', 'example', 'far', 'father', 'fax', 'fellow', 'female', 'final', 'finance', 'firm', 'firma', 'firmaet', 'first', 'flere', 'following', 'formand', 'fornavn', 'forward', 'forælder', 'forældre', 'founder', 'fra', 'from', 'fulde', 'full', 'følgende', 'første', 'gammel', 'garden', 'girl', 'given', 'glædelig', 'god', 'godkendelse', 'godkendt', 'godt', 'good', 'great', 'guest', 'guests', 'guide', 'gæst', 'gæster', 'happy', 'head', 'hele', 'hemmelig', 'her', 'here', 'holidays', 'human', 'hver', 'ialt', 'id', 'ikke', 'indehaver', 'ingen', 'intern', 'intet', 'ipsum', 'item', 'items', 'jeres', 'jul', 'jurist', 'kirkens', 'klient', 'klienten', 'known', 'konsulent', 'kontakt', 'koordinator', 'kors', 'kreditor', 'kunde', 'kunden', 'kunder', 'kundeservice', 'kvartal', 'kvinde', 'land', 'landlord', 'last', 'lead', 'leads', 'lejer', 'lejeren', 'letters', 'list', 'liste', 'looking', 'lorem', 'læge', 'lægehus', 'lægehuset', 'lærer', 'madam', 'mail', 'male', 'mand', 'marketing', 'master', 'may', 'medarbejder', 'medarbejdere', 'medlem', 'medlemmer', 'mellemnavn', 'member', 'members', 'merry', 'middle', 'minutes', 'mobil', 'mobile', 'mor', 'mother', 'møde', 'name', 'names', 'navn', 'navne', 'nedenfor', 'neither', 'new', 'next', 'no', 'none', 'nordisk', 'not', 'note', 'notes', 'novo', 'nr', 'number', 'nummer', 'nurse', 'ny', 'nye', 'nyt', 'nytår', 'næste', 'office', 'old', 'operations', 'oplyses', 'oplyst', 'optional', 'organisation', 'organization', 'other', 'others', 'our', 'ovenfor', 'overlæge', 'oversigt', 'owner', 'parent', 'parents', 'parter', 'parties', 'partner', 'partners', 'party', 'patient', 'patienten', 'pending', 'personale', 'phone', 'pige', 'placeholder', 'plan', 'please', 'point', 'points', 'politisk', 'practice', 'praktikant', 'president', 'principal', 'print', 'professor', 'project', 'projekt', 'provided', 'prøve', 'punkt', 'punkter', 'påkrævet', 'påske', 'rapport', 'rapporten', 'red', 'redacted', 'redaktør', 'ref', 'referat', 'referatet', 'relevant', 'reply', 'report', 'representative', 'repræsentant', 'required', 'resources', 'ring', 'rådgiver', 'salg', 'same', 'samme', 'sample', 'se', 'see', 'sekretær', 'self', 'sendt', 'senere', 'sent', 'several', 'sidste', 'signature', 'signed', 'sir', 'skolens', 'slettet', 'sommer', 'soon', 'speak', 'specialist', 'staff', 'status', 'steps', 'street', 'summary', 'supervisor', 'support', 'surname', 'svar', 'sygeplejerske', 'tabel', 'table', 'talk', 'tba', 'tbd', 'teacher', 'teknisk', 'tel', 'telefon', 'tenant', 'test', 'their', 'there', 'total', 'uden', 'udfyldes', 'udfyldt', 'udkast', 'udlejer', 'udvikler', 'ukendt', 'ukendte', 'under', 'underskrevet', 'underskrift', 'unknown', 'update', 'valgfri', 'various', 'vedhæftet', 'vedlagt', 'vej', 'venligst', 'version', 'vigtig', 'vigtige', 'vigtigt', 'virksomhed', 'virksomheden', 'vores', 'weekend', 'whom', 'withheld', 'xxx', 'year', 'your', 'økonomi'})*

Ikke oplyst”, “Signed by:
Both Parties”), or a line under a sign-off (“See Attached”), written by hand for nyms. None
is a name of any frequency; a phrase with one is no name read from its place.

* **Type:**
  Everyday words a form may hold where a name is asked for (”Navn

### nyms.lexicon.JOB_WORDS *= frozenset({'accountant', 'administrerende', 'advokat', 'advokatfuldmægtig', 'advokatsekretær', 'afdelingsleder', 'analyst', 'architect', 'arkitekt', 'assistant', 'associate', 'attorney', 'barrister', 'bogholder', 'ceo', 'cfo', 'chairman', 'chairperson', 'chairwoman', 'chefkonsulent', 'chief', 'consultant', 'cto', 'deputy', 'director', 'direktør', 'engineer', 'executive', 'financial', 'formand', 'fuldmægtig', 'ingeniør', 'journalist', 'junior', 'kasserer', 'konsulent', 'kontorchef', 'lawyer', 'legal', 'manager', 'managing', 'næstformand', 'officer', 'paralegal', 'personalechef', 'project', 'projektleder', 'revisor', 'sagsbehandler', 'sales', 'salgschef', 'secretary', 'sekretær', 'senior', 'solicitor', 'specialkonsulent', 'teamleder', 'vicedirektør', 'økonomichef'})*

A line made only of these words, under a name, says what the person does (“Advokat”,
“Senior Project Manager”): never part of the name (nyms#114). No word that is also a name
(a test checks the bundled lists), so none of partner, leder, smed, major.

### nyms.lexicon.JOINING_WORDS *= frozenset({'a', 'and', 'det', 'eller', 'en', 'et', 'og', 'or', 'the'})*

What a model takes for a person though it names no one (nyms#77, measured in
docs/research/gliner-measured-2026-12-10.md): a PERSON span made only of these words is
dropped by [`nyms.span_detect.GlinerDetector`](nyms.span_detect.html.md#nyms.span_detect.GlinerDetector). Joining words come with them
(“Sir or Madam”, “the customer”), though never alone (`Or` is a given name); not the titles
of [`BESIDE_NAMES`](#nyms.lexicon.BESIDE_NAMES), some of which are surnames (Herr).

### nyms.lexicon.LABELLED_NAME_DETECTOR *= 'labelled_name'*

The name of the detector in [`nyms.labelled`](nyms.labelled.html.md#module-nyms.labelled).

### nyms.lexicon.LABEL_HEADS *= frozenset({'account', 'address', 'adresse', 'arbejde', 'attachment', 'attachments', 'bemærk', 'bilag', 'cpr', 'cpr-nr', 'cvr', 'cvr-nr', 'direct', 'direkte', 'e-mail', 'email', 'emne', 'fwd', 'homepage', 'journal', 'journalnr', 'kontonr', 'mail', 'mobil', 'mobile', 'modtaget', 'note', 'phone', 'privat', 'private', 're', 'received', 'ref', 'reference', 'reply', 'sag', 'sagsnr', 'sendt', 'sent', 'subject', 'svar', 'telefon', 'tlf', 'vedr', 'web', 'website', 'work'})*

“, “Mobile
phone:”, “Cpr-nr.:”): a name wrapped onto the next line stops before such a line, as
before “Subject:” (nyms#87). Only known first words: “Holm sagde:” is a surname wrapped
into prose, and a shape rule cannot tell the two apart. Never a word that is also a name
(Case, Date, Dato, Reg). Lower case, compared casefolded.

* **Type:**
  first words of a field label whose later words may be lower case (”Sent from

### nyms.lexicon.LISTED_SURNAME_DETECTOR *= 'listed_surname'*

The detector of a common surname alone (`nyms.detect._listed_surname()`).

### nyms.lexicon.MONTHS_AS_NAMES *= ('April', 'June', 'Maj')*

a name only with a surname after them.

* **Type:**
  Months that are first names too

### nyms.lexicon.NEVER_SURNAMES *= frozenset({'att', 'attn', 'ceo', 'cfo', 'cto', 'emne', 'mobil', 'mvh', 'subject', 'telefon', 'tlf', 'vedr', 'vedrørende'})*

letter labels that are never a surname, though some are given names elsewhere (not Dato
or Hilsen: Dato is a Georgian given name and a Spanish surname): stripped from a trimmed
piece wherever they stand

### nyms.lexicon.NOBODYS_COMPONENTS *= frozenset({'accountant', 'administrerende', 'advokat', 'advokatfuldmægtig', 'advokatsekretær', 'afdelingsleder', 'analyst', 'architect', 'arkitekt', 'assistant', 'associate', 'attorney', 'barrister', 'bogholder', 'ceo', 'cfo', 'chairman', 'chairperson', 'chairwoman', 'chefkonsulent', 'consultant', 'cto', 'deputy', 'director', 'direktør', 'e-mail', 'email', 'executive', 'financial', 'formand', 'fuldmægtig', 'ingeniør', 'journalist', 'kasserer', 'konsulent', 'kontorchef', 'lawyer', 'legal', 'mail', 'manager', 'managing', 'mobil', 'mobile', 'næstformand', 'officer', 'paralegal', 'personalechef', 'phone', 'project', 'projektleder', 'revisor', 'sagsbehandler', 'salgschef', 'secretary', 'sekretær', 'senior', 'solicitor', 'specialkonsulent', 'teamleder', 'telefon', 'telephone', 'tlf', 'vicedirektør', 'web', 'økonomichef'})*

“Advokat” is
not “Hans Jensen Advokat” (nyms#114). A name the caller gives is another matter.

* **Type:**
  Words that alone never stand for a person, whatever name they were read into

### nyms.lexicon.NOBODYS_NAMES *= frozenset({'ceo', 'cfo', 'cto', 'mobil', 'telefon', 'tlf'})*

Coo is a surname;
not Tel, Fax: rare surnames): a value a detector stored with one (“Jensen CEO”, “Brown
Tlf”) never makes a lone “CEO” or “Tlf” stand for that person

* **Type:**
  abbreviations and labels that are no one’s name in any case (not COO

### nyms.lexicon.NOT_GIVEN_NAMES *= frozenset({'adjunkt', 'aunt', 'auntie', 'bager', 'bageren', 'bageri', 'bedstefar', 'bedstemor', 'biskop', 'borgmester', 'cafe', 'café', 'captain', 'chef', 'colonel', 'detective', 'doctor', 'doktor', 'dyrlæge', 'enkefru', 'familie', 'familien', 'familierne', 'families', 'family', 'farbror', 'farfar', 'farmor', 'faster', 'fisker', 'fiskeren', 'frisør', 'frisøren', 'fætter', 'gartner', 'gartneren', 'grandfather', 'grandma', 'grandmother', 'grandpa', 'granny', 'grosserer', 'gård', 'gårdejer', 'gården', 'hotel', 'inspector', 'jordemoder', 'kaptajn', 'konsul', 'kro', 'kroen', 'kusine', 'købmand', 'købmanden', 'landmand', 'lektor', 'lieutenant', 'læge', 'lægen', 'løjtnant', 'maler', 'mekaniker', 'morbror', 'morfar', 'mormor', 'moster', 'murer', 'nabo', 'naboen', 'nurse', 'oberst', 'officer', 'oldefar', 'oldemor', 'onkel', 'overlæge', 'provst', 'præst', 'præsten', 'rektor', 'restaurant', 'reverend', 'sergeant', 'skoleinspektør', 'skrædder', 'slagter', 'slagteren', 'smed', 'smeden', 'sygeplejerske', 'tandlæge', 'tante', 'tømrer', 'uncle', 'vognmand'})*

a trade, a
place, a family, a relative, a profession (“Bager Jensen”, “Hotel Christiansen”, “Familien
Jensen”, “Overlæge Nielsen”). Kept out of the name, as a title is, so only the surname is
replaced and the word never stands for the person in a later document (nyms#108). Never a
word that is also a given name (a test checks the bundled lists), nor a common surname
(Major, Judge, Baker, Smith, Butcher, Constable, Villa, Pastor). A rarer surname here
(Smed, Bager, Fisker) that opens a two-part surname with no given name before it stays
outside the name: the trade-off nyms#108 chose. Lower case, compared casefolded.

* **Type:**
  capitalised words that stand before a surname and are no one’s given name

### nyms.lexicon.NOT_NAMES *= frozenset({'and', 'att', 'attn', 'ceo', 'cfo', 'cto', 'dear', 'dr', 'eller', 'emne', 'et', 'frau', 'frk', 'fru', 'hej', 'herr', 'hi', 'hr', 'kære', 'madam', 'miss', 'mlle', 'mme', 'mobil', 'mr', 'mrs', 'ms', 'mvh', 'mx', 'og', 'or', 'prof', 'sir', 'subject', 'telefon', 'tlf', 'und', 'vedr', 'vedrørende'})*

what a trimmed piece loses at its ends

* **Type:**
  never a name, wherever it stands

### nyms.lexicon.ORGANISATION_ENDINGS *= ('team', 'teamet', 'teams', 'afdeling', 'afdelingen', 'department', 'dept', 'service', 'services', 'office', 'kontor', 'kontoret', 'sekretariat', 'sekretariatet', 'gruppe', 'gruppen', 'group', 'board', 'bestyrelse', 'bestyrelsen', 'udvalg', 'udvalget', 'committee', 'forening', 'foreningen', 'selskab', 'selskabet', 'holding', 'holdings', 'meeting', 'møde', 'mødet', 'solutions', 'ledelse', 'ledelsen', 'bogholderi', 'praksis', 'ordfører', 'vejleder', 'leder', 'chef')*

Word endings of a team, a body or a firm (“Kundeservice Teamet”, “Acme Holdings”).

### nyms.lexicon.PARTICLES *= frozenset({'af', 'da', 'de', 'den', 'der', 'di', 'du', 'la', 'le', 'ter', 'van', 'von'})*

What stands before a surname in small letters (“Mette von Lund”), never a name alone.

### nyms.lexicon.PEOPLE_LABELS *= frozenset({'afbud', 'apologies', 'attendees', 'deltager', 'deltagere', 'fraværende', 'participants', 'present', 'signatories', 'til stede', 'tilstede', 'underskrivere', 'vidner', 'witnesses'})*

Labels a list of people follows.

### nyms.lexicon.PERSON_LABELS *= frozenset({'afbud', 'apologies', 'attendee', 'attendees', 'caseworker', 'contact person', 'deltager', 'deltagere', 'fornavn og efternavn', 'fraværende', 'fulde navn', 'full name', 'guardian', 'kontaktperson', 'mødeleder', 'name', 'name and address', 'navn', 'navn og adresse', 'next of kin', 'nærmeste pårørende', 'ordstyrer', 'participant', 'participants', 'patient name', 'patientens navn', 'present', 'pårørende', 'referent', 'sagsbehandler', 'signatories', 'signed by', 'spouse', 'til stede', 'tilstede', 'underskrevet af', 'underskrivere', 'vidne', 'vidner', 'værge', 'witness', 'witnesses', 'ægtefælle'})*

Labels only a person follows (nyms#106). Not the labels that often take an organisation
(From, Til, Kunde, Client, Owner, Udlejer, Applicant, Chair, Author, Prepared by): a firm
stored as a person spreads through the project.

### nyms.lexicon.PERSON_LOWER_CASE_STOP_WORDS *= frozenset({'de', 'din', 'du', 'ham', 'he', 'her', 'hun', 'she', 'sin', 'sit', 'you'})*

a model’s PERSON span made only
of these, written in lower case, is noise (nyms#98). “you” and “her” in running text are
pronouns; “You” and “Her” may be surnames and are kept (fail closed). Each word here is
a surname or a name abroad (He, She, Her, You, Du, Sin, Sit, De, Hun, Din, Ham) that
hardly stands alone in lower case. Left off, because lower-case chat names people with
them or their short forms (“hej hans”, “hi min”, “hej sine”: the reviews of nyms#79 and
nyms#111): han, hans, vi, man, min, an, sine, dine, my, mine, sig, den.

* **Type:**
  Pronouns that are also names, so not in [`PRONOUNS`](#nyms.lexicon.PRONOUNS)

### nyms.lexicon.PRONOUNS *= frozenset({'alle', 'anybody', 'anyone', 'dem', 'deres', 'dig', 'dit', 'enhver', 'everybody', 'everyone', 'hende', 'hendes', 'hers', 'herself', 'him', 'himself', 'his', 'i', 'ingen', 'it', 'its', 'jeg', 'jer', 'jeres', 'me', 'mig', 'mit', 'myself', 'nobody', 'nogen', 'os', 'our', 'ours', 'ourselves', 'somebody', 'someone', 'their', 'theirs', 'them', 'themselves', 'they', 'us', 'vores', 'we', 'who', 'whom', 'your', 'yours', 'yourself', 'yourselves'})*

Pronouns and indefinites, English and Danish (“I” is also the Danish plural you). Left out
because they are also names (a name left in clear is a leak, a pronoun replaced is only
noise): han, ham, man, min, mine, din, dine, sin, sine, sig, sit, de, den, vi, hun, an, du,
my, he, she, her, you (He, She, You, Sit and Her are Chinese and Hmong surnames); some come
back in lower case through [`PERSON_LOWER_CASE_STOP_WORDS`](#nyms.lexicon.PERSON_LOWER_CASE_STOP_WORDS).

### nyms.lexicon.ROLE_NOUNS *= frozenset({'admin', 'administrator', 'afsender', 'afsenderen', 'ansat', 'ansatte', 'applicant', 'applicants', 'bruger', 'brugere', 'brugeren', 'brugerne', 'chefen', 'client', 'clients', 'colleague', 'colleagues', 'customer', 'customers', 'department', 'employee', 'employees', 'kollega', 'kollegaen', 'kollegaer', 'kolleger', 'kunden', 'kunder', 'kunderne', 'landlord', 'lederen', 'manager', 'managers', 'medarbejder', 'medarbejdere', 'medarbejderen', 'medarbejderne', 'member', 'members', 'modtager', 'modtageren', 'name', 'navn', 'navnet', 'patient', 'patients', 'people', 'recipient', 'staff', 'support', 'team', 'tenant', 'user', 'users', 'visitor', 'visitors'})*

Generic role nouns of forms and letters (“Customer”, “IT manager”, “Kunden”). Left out
because they are also surnames: partner, dommer, klager, kunde, leder, chef, guest, owner,
person, sender.

### nyms.lexicon.ROLE_SURNAMES *= frozenset({'leder', 'partner'})*

a job only after a
name that already ends in a common surname (“Ole Holm Jensen Partner”).

* **Type:**
  Jobs that are surnames too, and too often to be in [`JOB_WORDS`](#nyms.lexicon.JOB_WORDS)

### nyms.lexicon.SIGN_OFFS *= frozenset({'bedste hilsen', 'bedste hilsner', 'best', 'best regards', 'best wishes', 'bien cordialement', 'cheers', 'cordialement', 'de bedste hilsner', 'hilsen', 'hilsner', 'kh', 'kind regards', 'kærlig hilsen', 'kærlige hilsner', 'mange hilsner', 'mange tak', 'many thanks', 'med venlig hilsen', 'med venlige hilsner', 'mvh', 'regards', 'sincerely', 'sincerely yours', 'tak', 'thank you', 'thanks', 'venlig hilsen', 'venlige hilsner', 'vh', 'warm regards', 'warmest regards', 'yours faithfully', 'yours sincerely', 'yours truly'})*

Closing lines a sender’s name follows, on the next line or after them.

### nyms.lexicon.STATUS_WORDS *= frozenset({'absent', 'active', 'afbud', 'afvist', 'approved', 'attended', 'barsel', 'betalt', 'closed', 'done', 'drift', 'due', 'ferie', 'finance', 'frameldt', 'fravær', 'fri', 'færdig', 'godkendt', 'holiday', 'inactive', 'ja', 'køb', 'lager', 'leave', 'lukket', 'løn', 'mangler', 'maybe', 'måske', 'mødt', 'nej', 'ok', 'open', 'orlov', 'paid', 'pending', 'present', 'rask', 'rejected', 'sales', 'salg', 'sick', 'syg', 'tilmeldt', 'ubetalt', 'udeblevet', 'unpaid', 'yes', 'åben'})*

never the
surname a wide gap is read over for.

* **Type:**
  What a cell beside a name says of the person (”Anne  Ja”, ”Peter  Betalt”)

### nyms.lexicon.SURNAME_JOB_WORDS *= frozenset({'chief', 'engineer', 'junior', 'sales'})*

Job words that end a real name now and then (“Maria Garcia Sales”, “Neymar Santos Junior”):
after a name on its line they stay with it.

### nyms.lexicon.WORDY_SIGN_OFFS *= frozenset({'best', 'cheers', 'hilsen', 'hilsner', 'kh', 'regards', 'tak', 'thank you', 'thanks', 'vh'})*

with the name on the same
line, only before a comma or “!”.

* **Type:**
  Sign-offs that are ordinary words too (”Thanks. Action Items”)

### nyms.lexicon.fold_apostrophes(text)

*text* with the typographic apostrophe, which word processors put in for the typed
one, as the typed one: “O’Brien” and “O’Brien” are one name.

```pycon
>>> fold_apostrophes("O’Brien")
"O'Brien"
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.lexicon.name_words(names)

The words of *names*, casefolded and split at anything not a letter (as a trimmed piece
is): a name someone declared (“Anne Mobil”) outranks this module’s lists, so these words
are taken out of them.

```pycon
>>> sorted(name_words(["Anne Mobil", "Ib Ek-Fru"]))
['anne', 'ek', 'fru', 'ib', 'mobil']
```

* **Return type:**
  [`frozenset`](https://docs.python.org/3/builtins/stdtypes.html#frozenset)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
