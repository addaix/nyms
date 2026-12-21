"""A name above an address is pseudonymised and the address keeps all its parts (nyms#84, #86).

Each case checks what a leak hides behind: no word of the name and no part of the address
survives, and the round trip restores the input exactly. Which type covers the name line (a
PERSON of its own, or the ADDRESS that runs up into it, as on main) is not promised here:
a wrong type is noise, a word in clear is a leak. Unknown names after a label or alone on a
line are nyms#87.
"""

import re

import pytest

from nyms import Pseudonymiser
from nyms.detect import detect
from nyms.quasi import generalise_place_text


def _ps():
    return Pseudonymiser("t", store={}, key=b"k" * 32)


def _covered(text, parts):
    """No word of *parts* survives (each word checked alone, with word boundaries), no
    district letter is left beside a token, and the round trip is exact."""
    ps = _ps()
    out = ps.pseudonymise(text).text
    for word in " ".join(parts).split():
        assert not re.search(rf"(?<!\w){re.escape(word)}(?!\w)", out), (word, out)
    assert not re.search(r"\]\s+(?:[NS][ØV]?|[ØVKCMJ])\b", out), out
    assert ps.reidentify(out).text == text


@pytest.mark.parametrize(
    "text, parts",
    [
        # on main "Baker Street 221" was no address and "Jane Smith" was left in clear
        ("Jane Smith\nBaker Street 221", ["Jane", "Smith", "Baker", "221"]),
        (
            "Anne Holm\nH. C. Andersens Boulevard 12",
            ["Anne", "Holm", "Andersens", "12"],
        ),
        # two-letter Danish first names: on main "Ib Ek" stayed in clear
        ("Ib Ek\nH. C. Andersens Boulevard 12", ["Ib Ek", "Andersens", "12"]),
        ("Ib Ek ringede i går.", ["Ib Ek"]),
        ("Bo Ry\nNørregade 4", ["Bo Ry", "Nørregade"]),
        ("Ea Bø\nNørregade 4", ["Ea Bø", "Nørregade"]),
        ("Nørregade 4, 5230 Odense M", ["Nørregade", "5230", "Odense"]),
        ("Vestergade 2, 8260 Viby J", ["Vestergade", "8260", "Viby"]),
        # the district letter: on main the "C" stayed beside the address
        (
            "Mette Holm\nVestergade 12, 8000 Aarhus C",
            ["Mette", "Holm", "Vestergade", "Aarhus C"],
        ),
        (
            "Zerlinda Markovitz\nVestergade 12\n8000 Aarhus C",
            ["Zerlinda", "Markovitz", "Aarhus C"],
        ),
        # round 2 of the review: a role line between the name and the street
        (
            "Med venlig hilsen\nZerlinda Markovitz\nAdvokat\nVestergade 12\n8000 Aarhus C",
            ["Zerlinda", "Markovitz", "Vestergade", "Aarhus C"],
        ),
        ("Zerlinda\nMarkovitz\nVestergade 12", ["Zerlinda", "Markovitz", "Vestergade"]),
        ("Vi talte med Lise\nLund 4 gange i går.", ["Lise", "Lund"]),
        ("Anne\nLane 5", ["Anne"]),
        (
            "Hr. Jens Hansen\nH. C. Andersens\nBoulevard 12",
            ["Jens", "Hansen", "Andersens", "Boulevard"],
        ),
        ("Nørregade\n4, 1165 København K", ["Nørregade", "1165", "København"]),
    ],
)
def test_the_name_and_the_address_are_both_replaced(text, parts):
    _covered(text, parts)


def test_a_name_after_a_postal_district_letter_is_covered():
    for text in (
        "5000 Odense C. Zerlinda Markovitz ringer.",
        "Vi ses i 8000 Aarhus C. K. Holm ringer.",
    ):
        out = _ps().pseudonymise(text).text
        assert "Zerlinda" not in out and "Holm" not in out, out
    # "C. Ring" may be an initial and a name: the letter goes with it, and nothing is in clear
    _covered(
        "kontoret i Ulvsbækgade 22, 5000 Odense C. Ring",
        ["Ulvsbækgade", "5000", "Odense"],
    )


def test_a_lone_english_street_word_is_no_street():
    assert not [
        s for s in detect("Close 3 of the agreement") if s.entity_type == "ADDRESS"
    ]


@pytest.mark.parametrize(
    "text",
    [
        "Fra: Skat\n\nVi skal betale Skat i år.",
        "To: Whom It May Concern",
        "Dear Sir or Madam,",
    ],
)
def test_a_common_word_after_a_label_is_no_person(text):
    assert "PERSON" not in _ps().pseudonymise(text).text


def test_a_place_hierarchy_finds_the_town_inside_a_postal_district():
    assert (
        generalise_place_text("5000 Odense C", {"Odense": ["Odense Kommune"]})
        == "Odense Kommune"
    )
    assert (
        generalise_place_text("8000 Aarhus C", {"8000": ["Aarhus Kommune"]})
        == "Aarhus Kommune"
    )
    # only a trailing district letter is stripped: an inner word is never a key
    assert generalise_place_text("4660 Store Heddinge", {"Store": ["WRONG"]}) is None


@pytest.mark.parametrize(
    "text, parts",
    [
        # round 3: a street word or a street-like surname before a number took its first
        # digits and left the rest of the CPR or phone number in clear (main too for Holm)
        ("Diane Lane 010190-1234", ["010190-1234", "90-1234"]),
        ("Kings Court 0101901234", ["0101901234", "901234"]),
        ("Venue: Crown Court\n010190-1234", ["010190-1234", "90-1234"]),
        ("Mette Holm 010190-1234", ["Mette", "Holm", "010190-1234", "90-1234"]),
        ("Ring til Diane Lane 23 45 67 89", ["Diane", "45 67 89"]),
        ("Ring til Mette Holm 23 45 67 89", ["Mette", "Holm", "45 67 89"]),
        ("Nathan Lane 2345 6789", ["Nathan", "6789"]),
        # the fix review: an address before a phone number keeps its street
        ("Nørregade 4 23 45 67 89", ["Nørregade", "23 45 67 89"]),
        ("Nørregade 4 st. tv. 23 45 67 89", ["Nørregade", "23 45 67 89"]),
        ("Vestergade 112 23 45 67 89", ["Vestergade", "23 45 67 89"]),
        ("Nørregade 14 2345 6789", ["Nørregade", "2345 6789"]),
        ("Strandvejen 123 45 67", ["Strandvejen"]),
        ("Nørregade 12.3", ["Nørregade"]),
        ("Mette Holm 12.03.2024", ["Mette", "Holm"]),
        # a short name in capitals or as an acronym never eats the name after it
        ("IB METTE HANSEN", ["METTE", "HANSEN"]),
        ("SAGSØGER: IB METTE HANSEN", ["METTE", "HANSEN"]),
        ("EA Jens Peter Nielsen", ["Jens", "Peter", "Nielsen"]),
        ("Kursus: IB Anne Hansen underviser", ["Anne", "Hansen"]),
        # a range or a postcode after a hyphen keeps the address
        ("Nørregade 4-2100 København Ø", ["Nørregade"]),  # the postcode: as on main
        ("Mette Holm, Nørregade 4-1234", ["Mette", "Holm", "Nørregade"]),
        # hyphenated short names
        ("Ib-Ole ringede", ["Ib-Ole", "Ole"]),
        ("Bo-Erik ringede i går", ["Bo-Erik", "Erik"]),
        ("Ib-Ole og Bo-Erik", ["Ole", "Erik"]),
        # a district letter main knew stays in the address before the next sentence
        ("Vi bor på Nørregade 4, 1620 København V. Vi ses", ["Nørregade", "1620"]),
        (
            "Nørregade 4, 2300 København S. Mette Holm ringer",
            ["Nørregade", "Mette", "Holm"],
        ),
        # an initial after the town stays with its name
        ("8000 Aarhus\nC. Zylberstein ringer", ["Zylberstein"]),
        ("Vi ses i 8000 Aarhus J. Hansen ringer.", ["Hansen"]),
    ],
)
def test_a_number_after_a_street_word_is_never_split(text, parts):
    _covered(text, parts)


@pytest.mark.parametrize(
    "text, date",
    [
        ("decided in the Supreme Court 12 March 2024", "12 March 2024"),
        ("Venue: Supreme Court\n12.03.2024", "12.03.2024"),
    ],
)
def test_a_date_after_a_court_stays_a_date(text, date):
    assert ("DATE", date) in [(s.entity_type, s.text) for s in detect(text)]


@pytest.mark.parametrize(
    "text",
    [
        "Supreme Court 2021",
        "The Supreme Court 3 judges agreed",
        "European Court 2 times",
        "Times Square 2024 report",
        "Supreme Court 2",
        "Room 3, Supreme Court 2",
        "Nathan Lane 23",
        "Mr Lane 3",
        "Sarah Way 12",
    ],
)
def test_a_title_case_phrase_with_a_number_is_no_address(text):
    assert not [s for s in detect(text) if s.entity_type == "ADDRESS"], text


@pytest.mark.parametrize(
    "text",
    [
        "Hun tog IB i Aarhus.",
        "IB-eksamen er svær.",
        "Bo i en lejlighed er dyrt.",
        "Bo-fællesskabet mødes.",
        "Til Ea\n\nHej",
        "Ib.",
        "EA games",
    ],
)
def test_a_two_letter_name_alone_or_in_capitals_is_a_word(text):
    assert not [s for s in detect(text) if s.entity_type == "PERSON"], text


@pytest.mark.parametrize(
    "text",
    [
        # nyms#106's Verify cases
        "Navn: Zerlinda Markovitz",
        "Med venlig hilsen\nZerlinda Markovitz\nAdvokat",
        # the same, in other places a name follows a label or a sign-off
        "Name: Zerlinda Markovitz",
        "Kontaktperson:\tZerlinda Markovitz\nTlf: 12 34 56 78",
        "- Deltager: Zerlinda Markovitz",
        "Navn og adresse: Zerlinda Markovitz",
        "Name: Zerlinda B. Markovitz",
        "Name: Zerlinda van der Markovitz",
        "Best regards,\n\nZerlinda Markovitz",
        "Mvh\r\nZerlinda Markovitz\r\n",
        "Mvh. Zerlinda Markovitz",
        "Thanks,\nZerlinda Markovitz",
        # Danish writes no comma after a sign-off; "!" counts as one
        "Hilsen\nZerlinda Markovitz",
        "Tak\nZerlinda Markovitz",
        "Thanks!\nZerlinda Markovitz",
        "Cheers\n\nZerlinda Markovitz",
        "Thanks! Zerlinda Markovitz",
        "Deltagere:\n1. Zerlinda Markovitz\n2) Olek Quorndal",
        "Deltagere:\nAda Holm, formand\nZerlinda Markovitz, Olek Quorndal",
        "Cordialement\nZerlinda Markovitz",
        "Kind Regards\nZerlinda Markovitz",
        "Med Venlig Hilsen\nZerlinda Markovitz",
    ],
)
def test_an_unknown_name_after_a_person_label_or_a_sign_off_is_pseudonymised(text):
    ps = _ps()
    r = ps.pseudonymise(text)
    assert "Zerlinda" not in r.text and "Markovitz" not in r.text, r.text
    assert ps.reidentify(r.text).text == text


@pytest.mark.parametrize(
    "text, after",
    [
        ("Med venlig hilsen\nZerlinda Markovitz\nAdvokat", "Vi talte med en Advokat om sagen."),
        ("Best regards,\nZerlinda Markovitz\nLawyer", "We hired a Lawyer today."),
        ("Deltagere:\nZerlinda Markovitz\nOlek Quorndal", "Olek Quorndal skrev referatet."),
    ],
)
def test_the_name_is_its_own_line_and_nothing_more(text, after):
    """The span ends with the name's line: a title or the next name below is never part of
    it, so neither is stored as a piece of a person that spreads to later documents."""
    ps = _ps()
    r = ps.pseudonymise(text)
    persons = sorted(rec.original for rec in ps.mapping.records() if rec.entity_type == "PERSON")
    assert all("\n" not in p for p in persons) and "Zerlinda Markovitz" in persons, persons
    later = ps.pseudonymise(after)
    assert ps.reidentify(r.text).text == text and ps.reidentify(later.text).text == after
    if "Olek" in after:
        assert "Olek" not in later.text, later.text  # the next name is its own person
    else:
        assert later.text == after  # the title below the name is no person


def test_every_name_of_a_list_under_a_person_label_is_pseudonymised():
    text = "Deltagere:\nZerlinda Markovitz (formand)\n- Olek Quorndal\nXyla Brontë\n\nDagsorden"
    ps = _ps()
    r = ps.pseudonymise(text)
    for word in ("Zerlinda", "Markovitz", "Olek", "Quorndal", "Xyla", "Brontë"):
        assert word not in r.text, r.text
    assert r.text.endswith("\n\nDagsorden") and ps.reidentify(r.text).text == text


@pytest.mark.parametrize(
    "text",
    [
        "Emne: Vigtig Besked\nHej",  # a subject is no person label
        "Til: Kunden Service",  # Til often takes a firm: no person label
        "From: Acme Logistics",
        "Kunde: Nordisk Fjernvarme",
        "Udlejer: Boligforeningen Østjylland",
        "Name: Not Applicable",  # what a form writes for no name
        "Navn: Ikke Oplyst",
        "Signed by: Managing Director",  # a job title
        "Attendees:\nMarketing Lead\nSales Director",
        "Med venlig hilsen\nZerlinda Markovitz\n\nREFERAT AF MØDET",  # a blank line ends it
        "Deltagere:\nZerlinda Markovitz\n\nNæste Møde Holdes",
        "Referat\nVigtig Besked Udsendt",  # no label, no sign-off: a heading as before
        "To: Whom It May Concern",
        "Navn: Zerlinda",  # one word is never raised
        "Chair: Board Meeting",  # labels that take a body or a firm are no person labels
        "Applicant: Acme Holdings",
        "Deltagere:\nHele Bestyrelsen",  # a determiner first
        "Witness: Not Required",  # a negation first
        "Navn: Ikke Udfyldt",
        "Kontaktperson: Kundeservice Teamet",  # a team or a department
        "Udarbejdet af: Økonomi Afdelingen",
        "Name: First Last",  # a template's placeholder
        "Navn: Fornavn Efternavn",
        "Thanks. Action Items",  # a sign-off that is also a word needs its comma
        "Best\nPractice Guide",
        "Thanks,\n\n1. Next Steps",  # a list number after a sign-off: a heading
        "Med venlig hilsen\n12.\nKvartal Rapport",
        "Deltagere:\nAda Holm\nBudget Godkendt, men med ændringer",  # a sentence, not a role
        "Attendees:\nAda Holm\nAction Points, see below",
    ],
)
def test_a_firm_a_role_or_a_heading_is_not_raised_by_a_label(text):
    ps = _ps()
    r = ps.pseudonymise(text)
    out = r.text.split("\n")
    for line in text.split("\n"):  # every line but a real name's stays as it was
        if not any(name in line for name in ("Ada Holm", "Zerlinda Markovitz")):
            assert line in out, r.text
    assert ps.reidentify(r.text).text == text


def test_a_heading_below_a_list_is_not_a_labelled_name():
    # four capitalised words: a heading, not a name (what the heuristic makes of its last
    # two words is the same on main)
    text = "Deltagere:\nAda Holm\nReferat Godkendt Uden Bemærkninger"
    labelled = [s.text for s in detect(text) if s.detector == "labelled_name"]
    assert labelled == ["Ada Holm"]


def test_a_role_after_a_comma_keeps_the_name_on_its_line():
    text = "Deltagere:\nAda Holm, formand\nZerlinda Markovitz, Olek Quorndal"
    ps = _ps()
    out = ps.pseudonymise(text).text
    assert not re.search(r"\b(?:Ada|Holm|Zerlinda|Markovitz)\b", out), out
    assert ", formand" in out


@pytest.mark.parametrize(
    "form, later",
    [
        ("Name: See Attached", "See the report. It is Attached."),
        ("Signed by: Both Parties", "Both agreed."),
        ("Patient name: Baby Boy", "The Baby slept and the Boy played."),
        ("Navn: Oplyses Senere", "Det Oplyses i morgen; Senere kommer mere."),
        ("Deltagere:\nAda Holm\nBudget Godkendt", "Budget lagt. Godkendt i dag."),
    ],
)
def test_a_phrase_found_only_by_its_label_never_spreads_its_words(form, later):
    """A value found only by where it stands may be a form's phrase: stored whole, its words
    alone stand for no one in a later document (the round trip would bring the phrase back)."""
    ps = _ps()
    ps.pseudonymise(form)
    r = ps.pseudonymise(later)
    assert r.text == later, r.text


def test_a_labelled_name_also_found_by_its_shape_spreads_as_any_name():
    ps = _ps()
    ps.pseudonymise("Kontaktperson: Zerlinda Markovitz")
    assert "Zerlinda" in ps.pseudonymise("Zerlinda ringede.").text  # whole only
    ps = _ps()
    text = "Kontaktperson: Zerlinda Markovitz\n\nVi talte med Zerlinda Markovitz i går."
    r = ps.pseudonymise(text)
    assert ps.reidentify(r.text).text == text
    out = ps.pseudonymise("Zerlinda ringede igen.").text  # found in prose too: confirmed
    assert "Zerlinda" not in out, out


def test_a_whole_record_round_trips_through_its_store():
    from nyms.mapping import Record

    rec = Record("[PERSON_1]", "See Attached", "PERSON", "see attached", whole=True)
    assert Record.from_dict(rec.to_dict()) == rec
    assert "whole" not in Record("[PERSON_2]", "Ada Holm", "PERSON", "ada holm").to_dict()


def test_a_labelled_name_found_in_prose_in_a_later_document_spreads():
    ps = _ps()
    ps.pseudonymise("Kontaktperson: Zerlinda Markovitz")
    out = ps.pseudonymise("Vi talte med Zerlinda Markovitz i går. Zerlinda sagde ja.").text
    assert "Zerlinda" not in out, out
    assert "Markovitz" not in ps.pseudonymise("Markovitz ringede.").text


def test_a_labelled_name_found_in_prose_as_a_genitive_spreads():
    ps = _ps()
    ps.pseudonymise("Kontaktperson: Zerlinda Markovitz")
    ps.pseudonymise("Vi talte med Zerlinda Markovitzs hund.")
    assert "Zerlinda" not in ps.pseudonymise("Zerlinda ringede.").text


def test_a_phrase_found_only_by_its_label_is_in_no_file_name(tmp_path):
    from nyms.tree import pseudonymise_tree

    src = tmp_path / "src"
    src.mkdir()
    (src / "a_form.txt").write_text("Name: See Attached\n")
    (src / "Attached notes.txt").write_text("nothing\n")
    out = tmp_path / "out"
    pseudonymise_tree(src, out, pseudonymiser=_ps())
    assert (out / "Attached notes.txt").exists(), sorted(p.name for p in out.iterdir())


_SIGNED = "Med venlig hilsen\nQuilla Jens Brovgaard"


@pytest.mark.parametrize(
    "first",
    [
        "Brovgaard ringede i går.\n\n" + _SIGNED,  # a shorter span of its own, earlier
        _SIGNED,  # the run the heuristic finds overlaps the labelled one
    ],
)
def test_a_labelled_name_a_detector_of_its_own_also_finds_spreads(first):
    ps = _ps()
    out = ps.pseudonymise(first).text
    assert "Brovgaard" not in out, out
    assert "Brovgaard" not in ps.pseudonymise("Brovgaard ringede.").text


def test_a_labelled_name_found_by_a_detector_of_its_own_spreads_in_a_batch(
    tmp_path, monkeypatch
):
    import nyms.text

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("NYMS_KEY", "ab" * 32)
    nyms.text._cache.clear()
    try:
        out = nyms.text.pseudonymise_texts(
            [_SIGNED, "Brovgaard ringede."], project="whole", detection="deterministic"
        )
    finally:
        nyms.text._cache.clear()
    assert "Brovgaard" not in out[1], out


def test_a_labelled_name_found_by_a_detector_of_its_own_is_in_file_names(tmp_path):
    from nyms.tree import pseudonymise_tree

    src = tmp_path / "src"
    src.mkdir()
    (src / "a.txt").write_text(_SIGNED + "\n")
    (src / "Brovgaard notes.txt").write_text("nothing\n")
    out = tmp_path / "out"
    pseudonymise_tree(src, out, pseudonymiser=_ps())
    assert not any("Brovgaard" in p.name for p in out.iterdir()), list(out.iterdir())


def test_merge_keeps_another_writers_alias_and_whole_only_if_both_say_so():
    from nyms.mapping import MappingStore, Record

    store = MappingStore({})
    s = store.add("PERSON", "See Attached", whole=True)
    store.add_alias_form(s, "PERSON", "Attached Notes")
    theirs = Record.from_dict(store._store[s])
    mine = Record(s, "See Attached", "PERSON", "see attached", whole=False)
    assert store.merge({s: mine.to_dict()})
    merged = store.record(s)
    assert merged.aliases == theirs.aliases and not merged.whole


@pytest.mark.parametrize("below", ["Senior Partner", "Nordisk Bank", "Sendt fra min iPhone"])
@pytest.mark.parametrize("closing", ["Kind regards,", "Med venlig hilsen"])
def test_a_name_after_a_sign_off_spreads_as_main_spread_it(closing, below):
    ps = _ps()
    text = f"{closing}\nZerlinda Markovitz\n{below}"
    out = ps.pseudonymise(text).text
    assert "Zerlinda" not in out and "Markovitz" not in out, out
    assert ps.reidentify(out).text == text
    later = ps.pseudonymise("Markovitz called.").text
    # where main read the name alone it spread; under "Med venlig hilsen" with a Title Case
    # line below, main read a four-word heading and left all of it in clear
    spread_on_main = closing.endswith(",") or below.startswith("Sendt")
    assert ("Markovitz" not in later) if spread_on_main else True, later


def test_a_name_after_a_bare_closing_word_never_spreads():
    ps = _ps()
    ps.pseudonymise("Tak\nAction Items")
    assert ps.pseudonymise("Action taken.").text == "Action taken."



@pytest.mark.parametrize(
    "first, later",
    [
        ("Hilsen\n\nZerlinda Markovitz\nTlf. 12 34 56 78", "Markovitz called yesterday."),
        ("Tak\n\nZerlinda Markovitz\nHead of Legal", "Markovitz called yesterday."),
    ],
)
def test_a_name_under_a_bare_closing_word_spreads_where_it_did(first, later):
    ps = _ps()
    ps.pseudonymise(first)
    assert "Markovitz" not in ps.pseudonymise(later).text


@pytest.mark.parametrize(
    "first, later",
    [
        ("Thanks!\nNext Steps", "Next week we meet."),
        ("Mvh.\nNæste Skridt", "Næste uge mødes vi."),
        ("Thanks! Next Steps", "Next week we meet."),
    ],
)
def test_a_phrase_after_a_closing_stop_never_spreads(first, later):
    ps = _ps()
    ps.pseudonymise(first)
    assert ps.pseudonymise(later).text == later


def test_spreading_after_a_sign_off_follows_the_policy():
    from nyms.policy import Policy

    ps = Pseudonymiser("t", store={}, key=b"k" * 32, policy=Policy.strict())
    ps.pseudonymise("Mvh.\nZerlinda Markovitz\nTlf. 12 34 56 78")
    out = ps.pseudonymise("Markovitz called yesterday. Vi talte med Zerlinda i går.").text
    assert "Markovitz" not in out and "Zerlinda" not in out, out
    ps = Pseudonymiser("t", store={}, key=b"k" * 32, policy=Policy.default(min_score=0.55))
    ps.pseudonymise("Thanks,\nNext Steps")
    assert ps.pseudonymise("Next week we meet.").text == "Next week we meet."


@pytest.mark.parametrize(
    "text",
    [
        "Med venlig hilsen,\n\nZerlinda Markovitz\nOlek Quorndal",
        "Thanks, Zerlinda Markovitz\nOlek Quorndal",
        "Tak,\nOlek Brontë\nOlek Quorndal",
    ],
)
def test_a_name_on_the_line_under_a_labelled_name_is_read_too(text):
    ps = _ps()
    out = ps.pseudonymise(text).text
    assert not re.search(r"Markovitz|Quorndal|Brontë", out), out
    assert ps.reidentify(out).text == text


@pytest.mark.parametrize(
    "text",
    [
        "Med venlig hilsen,\nZerlinda Markovitz\nOlek",
        "Med venlig hilsen,\nZerlinda Markovitz\nMaj Hansen",
        "Med venlig hilsen,\nZerlinda Markovitz\nClaude Fournier",
        "Med venlig hilsen,\nZerlinda Markovitz\nOlek van Quorndal",
        "Med venlig hilsen,\nZerlinda Markovitz\nMaj Hansen\nBent Hansen",
    ],
)
@pytest.mark.parametrize("strict", [False, True])
def test_what_a_second_reading_misses_stays_the_name_main_held(text, strict):
    from nyms.policy import Policy

    ps = Pseudonymiser(
        "t", store={}, key=b"k" * 32, policy=Policy.strict() if strict else Policy.default()
    )
    out = ps.pseudonymise(text).text
    assert not re.search(r"Olek|Maj|Hansen|Claude|Fournier|Quorndal", out), out
    assert ps.reidentify(out).text == text


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        ("Med venlig hilsen,\nZerlinda Markovitz\nSenior Partner", "Senior Partner"),
        ("Best regards,\nZerlinda Markovitz\nLawyer", "Lawyer"),
    ],
)
def test_a_job_line_under_a_signed_name_is_no_person(text, kept):
    ps = _ps()
    out = ps.pseudonymise(text).text
    assert kept in out and "Markovitz" not in out, out


def test_a_company_line_under_a_signed_name_is_the_company():
    ps = _ps()
    out = ps.pseudonymise("Med venlig hilsen,\nZerlinda B. Markovitz\nAcme ApS").text
    assert out == "Med venlig hilsen,\n[PERSON_1]\n[ORG_1]", out


def test_a_name_then_a_company_line_keeps_the_surname_a_component():
    ps = _ps()
    first = ps.pseudonymise("Mvh.\nAnne Holm\nAcme ApS").text
    assert first == "Mvh.\n[PERSON_1]\n[ORG_1]", first
    assert "Holm" not in ps.pseudonymise("Anne Holm kom. Holm ringede.").text
    assert ps.pseudonymise("Acme kom.").text == "Acme kom."


@pytest.mark.parametrize("text", [
    "Med venlig hilsen,\nZerlinda Markovitz\nApril Nurse",
    "Med venlig hilsen,\nZerlinda Markovitz\nMaj Lærer",
])
def test_a_stop_word_name_beside_a_job_word_stays_a_name(text):
    out = _ps().pseudonymise(text).text
    assert not re.search(r"April|Maj|Markovitz", out), out


def test_a_company_under_a_same_line_sign_off_is_the_company():
    out = _ps().pseudonymise("Mvh. Zerlinda B. Markovitz\nAcme ApS").text
    assert out == "Mvh. [PERSON_1]\n[ORG_1]", out


def test_a_signed_name_over_an_office_line_still_spreads():
    ps = _ps()
    ps.pseudonymise("Med venlig hilsen\nAnne Holm\nKontor Aarhus")
    assert "Holm" not in ps.pseudonymise("Mød Holm i morgen.").text


@pytest.mark.parametrize("text", [
    "Cheers\nAnne Holm\nMarkovitz Quorndal",
    "Mvh.\nAnne Holm\nJensen",
])
def test_the_line_under_a_first_name_signature_stays_a_name(text):
    out = _ps().pseudonymise(text).text
    assert not re.search(r"Holm|Markovitz|Quorndal|Jensen", out), out


def test_a_declared_name_over_two_lines_round_trips():
    ps = Pseudonymiser("t", store={}, key=b"k" * 32, names=["Anne Holm Jensen"])
    text = "Mvh.\nAnne Holm\nJensen"
    out = ps.pseudonymise(text).text
    assert ps.reidentify(out).text == text, out
