"""Convert rows of Gretel's synthetic PII set to the labelled format of ``detectors.py``.

``gretelai/gretel-pii-masking-en-v1`` (Apache-2.0, English, synthetic documents with their
entities listed) is a second labelled set that nobody in this project wrote, to check the
synthetic comms set for the bias of its author. Rows come from the Hugging Face datasets
server; nothing is committed::

    python misc/eval/gretel.py --n 60 --out /some/dir/gretel_60.json
    python misc/eval/detectors.py --data /some/dir/gretel_60.json

Types map onto the nyms taxonomy (people, e-mail, phone, address, identifier numbers,
credentials); every other Gretel type (dates, dates of birth, IP addresses, companies,
places) is ``optional``: neither required nor a false positive.
"""

from __future__ import annotations

import argparse
import ast
import json
import urllib.request
from pathlib import Path

URL = (
    "https://datasets-server.huggingface.co/rows?dataset=gretelai%2Fgretel-pii-masking-en-v1"
    "&config=default&split=test&offset={offset}&length={length}"
)
TYPE_MAP = {
    "PERSON": ("first_name", "last_name", "name", "user_name"),
    "EMAIL": ("email",),
    "PHONE": ("phone_number", "fax_number"),
    "ADDRESS": ("street_address", "address"),
    "ID_NUMBER": (
        "medical_record_number", "ssn", "customer_id", "employee_id", "license_plate",
        "credit_card_number", "bank_routing_number", "account_number", "vehicle_identifier",
        "device_identifier", "unique_identifier", "certificate_license_number",
        "health_plan_beneficiary_number", "tax_id", "biometric_identifier", "passport_number",
        "driver_license_number", "national_id", "iban",
    ),
    "CREDENTIAL": ("password", "api_key"),
}  # fmt: skip
_BY_GRETEL = {g: ours for ours, gs in TYPE_MAP.items() for g in gs}


def fetch(n: int, offset: int = 0) -> list[dict]:
    rows = []
    while len(rows) < n:
        length = min(100, n - len(rows))
        with urllib.request.urlopen(URL.format(offset=offset, length=length)) as r:
            batch = json.load(r)["rows"]
        if not batch:
            break
        rows.extend(b["row"] for b in batch)
        offset += length
    return rows


def convert(row: dict, i: int) -> dict:
    sensitive, optional = [], []
    for e in ast.literal_eval(row["entities"]):
        ours = next((_BY_GRETEL[t] for t in e["types"] if t in _BY_GRETEL), None)
        if ours:
            sensitive.append({"text": e["entity"], "type": ours})
        else:
            optional.append(e["entity"])
    return {
        "id": f"g{i:03d}",
        "channel": row.get("document_type", ""),
        "lang": "en",
        "text": row["text"],
        "sensitive": sensitive,
        "optional": optional,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--n", type=int, default=60)
    ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    msgs = [convert(r, i) for i, r in enumerate(fetch(a.n, a.offset), 1)]
    a.out.write_text(json.dumps(msgs, ensure_ascii=False, indent=1))
    print(
        f"{len(msgs)} rows, {sum(len(m['sensitive']) for m in msgs)} sensitive items -> {a.out}"
    )


if __name__ == "__main__":
    main()
