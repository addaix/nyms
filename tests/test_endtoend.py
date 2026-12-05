"""The end-to-end harness (misc/eval/endtoend.py) runs offline with its fake cloud model."""

import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "endtoend", Path(__file__).resolve().parents[1] / "misc" / "eval" / "endtoend.py"
)
e2e = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(e2e)


def test_the_harness_round_trips_with_the_fake_cloud_model():
    totals = e2e.run(e2e.documents(limit=8), cloud=e2e.fake_cloud)
    assert set(totals) == {"shift", "token"}
    for row in totals.values():
        assert row["leaks"] == 0 and row["unmatched"] == 0
        assert row["summary"] > 0.9 and row["reply"] > 0.9
    # the shifted dates come back as the original dates: deadlines match at least as well
    assert totals["shift"]["deadlines"] >= totals["token"]["deadlines"]


def test_scoring_helpers():
    assert e2e.f1({"a"}, {"a"}) == 1.0 and e2e.f1({"a"}, {"b"}) == 0.0 and e2e.f1(set(), set()) == 1.0
    assert e2e.date_set("on 3 March 2026 and 2026-03-03") == e2e.date_set("2026-03-03")


def test_the_default_backend_is_the_fake_one():
    assert e2e.make_cloud("fake") is e2e.fake_cloud
