"""The invented Danish labelled set (misc/eval/data/da_synthetic.json) and its scoring."""

import importlib.util
import json
import re
from pathlib import Path

import pytest

from nyms.detect import cvr_ok, iban_ok

EVAL = Path(__file__).resolve().parents[1] / "misc" / "eval"
MESSAGES = json.loads((EVAL / "data" / "da_synthetic.json").read_text("utf-8"))


@pytest.fixture(scope="module")
def ev():
    spec = importlib.util.spec_from_file_location("nyms_det_eval", EVAL / "detectors.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_label_is_found_in_its_message(ev):
    assert len(MESSAGES) == len({m["id"] for m in MESSAGES}) == 100
    for m in MESSAGES:
        for item in m["sensitive"]:
            person = item["type"] == "PERSON"
            assert ev.occurrences(m["text"], item["text"], genitive=person), item
        for value in m["optional"]:
            assert ev.occurrences(m["text"], value), value


def test_cpr_cvr_iban_and_mail_are_made_up():
    """No CPR serial number, no CVR that passes its check, reserved mail domains, bank 9999."""
    for m in MESSAGES:
        for cpr in re.findall(r"(?<!\+)\b\d{6}[- ]?\d{4}\b", m["text"]):
            assert cpr.endswith("0000") or cpr.startswith("00"), cpr
        for cvr in re.findall(r"CVR\D{0,12}(\d{8})\b", m["text"]):
            assert not cvr_ok(cvr), cvr
        for mail in re.findall(r"\S+@(\S+\.\w+)", m["text"]):
            assert re.search(r"(^|\.)example(\.\w+)?$", mail), mail
        for iban in re.findall(r"DK\d{16}", m["text"]):
            assert iban_ok(iban) and iban[4:8] == "9999"


def test_a_name_in_the_genitive_is_an_occurrence(ev):
    text = "Storms mor, Storm og Stormsen"
    assert ev.occurrences(text, "Storm", genitive=True) == [(0, 5), (12, 17)]
    assert ev.occurrences(text, "Storm") == [(12, 17)]


def test_a_name_inside_an_optional_string_is_no_person(ev):
    message = {
        "text": "Karens Køkken er lukket, siger Karen",
        "sensitive": [{"text": "Karen", "type": "PERSON"}],
        "optional": ["Karens Køkken"],
    }
    assert [row["status"] for row in ev.score_message(message, [])["gold"]] == ["missed"]


def test_the_deterministic_pass_leaves_nothing_in_clear_that_it_used_to_hide(ev):
    r = ev.run_setup("deterministic", MESSAGES, outdir=None)
    assert r["failures"] == 0
    left = {miss.replace(":missed:", ":").replace(":partial:", ":") for miss in r["misses"]}
    assert not left - set(LEFT.strip().splitlines())
    assert r["missed"] <= MISSED and r["false_positives"] <= FALSE_POSITIVES


#: What the deterministic pass left in clear, whole or in part, when the set was made. Take a
#: line out when a change finds it; a change that needs a new line leaks a name.
LEFT = """
da002:Åse
da002:Regitze
da004:Gorm
da005:jeppe
da007:mikkel
da009:Hjørdis Mølbak
da010:4471
da012:Øjvind
da020:Rugbroed-8821!x
da026:Sif Aagesen
da029:@tbondegaard
da030:@SofieLyng
da030:@kvist_anders
da031:0010445632
da031:MA-20714
da034:Bo
da035:Maj
da042:Gudrun
da044:Cæcilie
da045:Winther
da046:TENNA BRINK
da046:AGNETHE LILLELUND
da047:Zenia
da048:Rasmus R
da048:rasmus k
da050:villads.krogh
da050:Kaffekande!2291
da050:Oluf
da056:DV 40 118
da059:Esben
da060:Per
da062:Karsten
da063:Nguyen Thi Lan
da063:77 104 385
da064:Mohammed
da068:Lindegaard
da076:glemsel_opdigtet_ikke_aegte_5678
da077:Palle
da078:Szymański
da083:Berg
da084:Osvald
da085:Robin
da085:7719#
da086:svend åge
da086:@svendaage_torskefisker7
da088:Elna Tofte Krabbe
da090:Carsten B
da091:Ali
da094:WBK 204771 K
da095:Preben Ø
da095:58214
da096:884210
da097:von Bülow-Rand
da100:Ragnhild
"""
MISSED = 50
FALSE_POSITIVES = 2
