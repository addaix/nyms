# A labelled Danish set (2026-12-24)

*Supports addaix/nyms#21. Set: `misc/eval/data/da_synthetic.json`; script, policy and scoring as in [detectors-measured-2026-12-02.md](detectors-measured-2026-12-02.md).*

`python misc/eval/detectors.py --setups deterministic --data misc/eval/data/da_synthetic.json`

## What is in it

100 short messages in Danish: 40 e-mail, 28 WhatsApp, 18 Slack, 14 SMS; 10 hold nothing sensitive. People (names with æ, ø and å, in lower case, in capitals, in the genitive, double names, handles, names that are also words: Bo, Maj, Per, Lone, Sommer), CPR numbers with a hyphen, a space and neither, Danish addresses and phone formats, account, case and staff numbers, an IBAN, passwords and codes. Companies and their CVR numbers, authorities, public places, dates, amounts and one cat are labelled *optional*.

**Everything is invented.** CPR numbers end in 0000, bank codes are 9996 to 9999, CVR numbers fail their check digit, mail domains are the reserved `example` ones. Denmark reserves no phone numbers for fiction, so a phone number may exist, and so may a street address, the number plate, the MobilePay number or a handle; none is tied to anyone. A few public bodies and a festival are named by their real names, with nothing said about them.

## How it was labelled

Written and labelled by Claude Opus. A second reader (another session of the same model family) labelled the bare texts without seeing the labels; the differences were settled one by one. On the texts as they were then, they agreed on 195 labels, of 198 and 199. The corrections that followed, and a later review, changed some messages; the set now has 200 labels. The second reader's view was taken on a parcel code and on a surname cut to its initial, the first's on the bank registration number before an account number (optional, not part of the label). The second reader also corrected the Danish of some fifteen messages.

**Limits.** The issue asks for texts written by a model of another family than the detectors measured, and for a look by a Danish reader. Neither has been done: figures for a Claude detector on this set would flatter it. It measures the deterministic pass, and changes to it.

## Result

| detection | recall | leaks (missed + partial) | false positives | precision |
|---|---|---|---|---|
| `deterministic` | 0.729 | 50 + 6 | 2 | 0.988 |

By type: addresses 11/11, phones 13/13, e-mail 5/5, IBAN 1/1, people 110/154, identifiers 10/16, credentials 1/7.

What it leaves: first names alone that the bundled list does not have, or that are common words (Bo, Maj, Per), names in lower case and handles, whole names in capitals, some whole names the list does not have (Hjørdis Mølbak, Sif Aagesen, Nguyen Thi Lan), a surname alone or cut to its initial, a bank account number, passwords and codes, a staff number, a MobilePay number, a foreign national's number, a number plate and part of a bicycle's frame number. All of these are what a model pass is for. The two false positives are "NY TID" and "Sognepræst".

`tests/test_danish_eval_set.py` holds the list of what is left, and fails when a string that is not on it stays in clear.

A person's name before the genitive `s` ("Storms mor") now counts as an occurrence, and the `s` is not part of it. Inside a longer optional string ("Karens Køkken", a café) it does not. The figures of the earlier set are the same with and without that.
