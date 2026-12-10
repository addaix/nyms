"""Markdown around tokens and names, the manifest checked on the way back, PDF text layers (addaix/nyms#6)."""

import json

import pytest

from nyms.core import Pseudonymiser
from nyms.documents import pdf_text
from nyms.tree import MANIFEST_NAME, pseudonymise_tree, reidentify_tree


def _nym(*names):
    return Pseudonymiser("t", names=names, store={}, key=b"k" * 32)


@pytest.mark.parametrize(
    "text",
    [
        "_Mette Nielsen_ svarede.",
        "x_Mette Nielsen og __Mette Nielsen__",
        "*Mette Nielsen*, **Mette Nielsen**, ~~Mette Nielsen~~, `Mette Nielsen`",
    ],
)
def test_a_token_inside_markdown_emphasis_comes_back(text):
    nym = _nym("Mette Nielsen")
    out = nym.pseudonymise(text).text
    assert "Mette" not in out and nym.reidentify(out).text == text


@pytest.mark.parametrize(
    "text, expected",
    [
        ("**Hans** Jensen ringede.", "**[PERSON_1]** ringede."),
        ("_Hans_ Jensen ringede.", "_[PERSON_1]_ ringede."),
        ("*Hans* *Jensen* ringede.", "*[PERSON_1]* ringede."),
        ("`Hans` Jensen", "`[PERSON_1]`"),
    ],
)
def test_a_name_split_by_emphasis_is_one_token(text, expected):
    nym = _nym("Hans Jensen")
    out = nym.pseudonymise(text).text
    assert out == expected
    assert nym.reidentify(out).text.count("Hans Jensen") == 1


def test_parts_of_a_name_apart_stay_apart():
    nym = _nym("Hans Jensen")
    out = nym.pseudonymise("Hans ringede.\n\n**Jensen** svarede.").text
    assert out == "[PERSON_1] ringede.\n\n**[PERSON_1]** svarede."


def test_the_way_back_says_what_changed_since_the_tree_was_written(tmp_path):
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "a.md").write_text("Hans Jensen ringede.")
    (tmp_path / "in" / "b.md").write_text("Intet.")
    nym = _nym("Hans Jensen")
    manifest = pseudonymise_tree(tmp_path / "in", tmp_path / "out", pseudonymiser=nym)
    assert "records" not in manifest  # nothing about the project beyond this tree
    (tmp_path / "out" / "a.md").write_text("[PERSON_1] ringede igen.")
    (tmp_path / "out" / "b.md").unlink()
    (tmp_path / "out" / "c.md").write_text("Nyt.")
    done = reidentify_tree(tmp_path / "out", tmp_path / "back", pseudonymiser=nym)
    assert (done["manifest"], done["edited"], done["added"], done["missing"]) == (
        "read",
        ["a.md"],
        ["c.md"],
        ["b.md"],
    )
    forgetful = _nym()
    lost = reidentify_tree(
        tmp_path / "out", tmp_path / "back2", pseudonymiser=forgetful
    )
    assert lost["unmatched"] == ["[PERSON_1]"]


def test_a_folder_nyms_did_not_write_has_no_manifest_to_check(tmp_path):
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "a.md").write_text("[PERSON_1] ringede.")
    done = reidentify_tree(tmp_path / "in", tmp_path / "back", pseudonymiser=_nym())
    assert done["manifest"] == "none" and "edited" not in done


def _build_pdf(objects: list[bytes]) -> bytes:
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return out


def _stream(data: bytes, extra: bytes = b"") -> bytes:
    return b"<< /Length %d %s >>\nstream\n" % (len(data), extra) + data + b"\nendstream"


_FONT = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"


def _pdf(text: str) -> bytes:
    """A one-page PDF whose text layer is *text* (ASCII, one line)."""
    return _build_pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
            _FONT,
            _stream(f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()),
        ]
    )


def _nested_pdf(depth: int) -> bytes:
    """A tiny PDF whose page draws a form that draws the next one four times, *depth*
    deep: 4 ** depth drawings of one line of text."""
    form = b"/Type /XObject /Subtype /Form /BBox [0 0 1 1] /Resources << /Font << /F1 4 0 R >>"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> /XObject << /X 6 0 R >> >> /Contents 5 0 R >>",
        _FONT,
        _stream(b"/X Do"),
    ]
    for i in range(depth):
        objects.append(
            _stream(
                b"/X Do /X Do /X Do /X Do",
                form + b" /XObject << /X %d 0 R >> >>" % (7 + i),
            )
        )
    objects.append(
        _stream(b"BT /F1 12 Tf 72 720 Td (Hans Jensen) Tj ET", form + b" >>")
    )
    return _build_pdf(objects)


def test_a_pdf_is_read_through_its_text_layer_into_the_tree(tmp_path):
    pytest.importorskip("pypdf")
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "brev.pdf").write_bytes(_pdf("Hans Jensen ringede i dag."))
    assert "Hans Jensen" in pdf_text(tmp_path / "in" / "brev.pdf")
    manifest = pseudonymise_tree(
        tmp_path / "in", tmp_path / "out", pseudonymiser=_nym("Hans Jensen")
    )
    assert [f["path"] for f in manifest["files"]] == ["brev.pdf.txt"]
    assert "[PERSON_1]" in (tmp_path / "out" / "brev.pdf.txt").read_text()
    assert not (tmp_path / "out" / "brev.pdf").exists()


def test_a_pdf_without_text_or_not_a_pdf_is_refused(tmp_path):
    pytest.importorskip("pypdf")
    (tmp_path / "blank.pdf").write_bytes(_pdf(""))
    (tmp_path / "fake.pdf").write_bytes(b"not a pdf at all")
    with pytest.raises(ValueError, match="no text layer"):
        pdf_text(tmp_path / "blank.pdf")
    with pytest.raises(ValueError):
        pdf_text(tmp_path / "fake.pdf")


@pytest.mark.parametrize(
    "text",
    [
        "**Hans Jensen** **Hans Jensen**",
        "* Hans Jensen\n* Hans Jensen\n",
        "```\nHans\n```\nJensen",
        "*Hans Jensen* og *Hans Jensen*",
    ],
)
def test_separate_mentions_lines_and_fences_are_never_joined(text):
    nym = _nym("Hans Jensen")
    back = nym.reidentify(nym.pseudonymise(text).text).text
    assert back.count("Hans Jensen") >= text.count("Hans Jensen")  # none swallowed
    assert back.count("\n") == text.count("\n")
    assert back.count("```") == text.count("```")


def test_a_merged_token_is_bare_in_the_mapping():
    result = _nym("Hans Jensen").pseudonymise("**Hans** Jensen ringede.")
    assert result.mapping == {"[PERSON_1]": "Hans Jensen"}


def test_a_token_after_a_letter_is_code_not_a_token():
    nym = _nym("Hans Jensen")
    nym.pseudonymise("Hans Jensen")
    assert (
        nym.reidentify("data[person_1] = 3; _[PERSON_1]_").text
        == "data[person_1] = 3; _Hans Jensen_"
    )


@pytest.mark.parametrize(
    "manifest",
    [
        "{not json",
        '{"version": 99, "files": []}',
        '{"version": 1, "files": 7}',
    ],
)
def test_a_tampered_manifest_is_unreadable_not_a_crash(tmp_path, manifest):
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "a.md").write_text("Intet.")
    (tmp_path / "in" / "nyms-manifest.json").write_text(manifest)
    done = reidentify_tree(tmp_path / "in", tmp_path / "back", pseudonymiser=_nym())
    assert done["manifest"] == "unreadable"


def test_odd_manifest_paths_are_ignored(tmp_path):
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "a.md").write_text("Intet.")
    bad = {
        "version": 1,
        "files": [
            {"path": "\x1b[31mevil", "sha256": "0"},
            {"path": "../x", "sha256": "0"},
        ],
    }
    (tmp_path / "in" / "nyms-manifest.json").write_text(json.dumps(bad))
    done = reidentify_tree(tmp_path / "in", tmp_path / "back", pseudonymiser=_nym())
    assert done["missing"] == []


@pytest.mark.parametrize(
    "error", [RecursionError, NotImplementedError, TypeError, MemoryError]
)
def test_any_failure_inside_pypdf_leaves_the_pdf_out(tmp_path, monkeypatch, error):
    pypdf = pytest.importorskip("pypdf")

    def boom(*args, **kwargs):
        raise error("inside pypdf")

    monkeypatch.setattr(pypdf, "PdfReader", boom)
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "a.md").write_text("Hans Jensen ringede.")
    (tmp_path / "in" / "b.pdf").write_bytes(_pdf("Hans Jensen."))
    with pytest.raises(ValueError):
        pdf_text(tmp_path / "in" / "b.pdf")
    manifest = pseudonymise_tree(
        tmp_path / "in", tmp_path / "out", pseudonymiser=_nym()
    )
    assert [f["path"] for f in manifest["files"]] == ["a.md"]


def test_a_pdf_with_too_much_page_content_is_refused(tmp_path, monkeypatch):
    pytest.importorskip("pypdf")
    import nyms.documents as documents

    monkeypatch.setattr(documents, "MAX_PDF_PAGE_CONTENT", 10)
    (tmp_path / "b.pdf").write_bytes(_pdf("Hans Jensen ringede i dag."))
    with pytest.raises(ValueError, match="page content"):
        pdf_text(tmp_path / "b.pdf")


def test_drawings_inside_drawings_cannot_outrun_the_budget(tmp_path, monkeypatch):
    pytest.importorskip("pypdf")
    import nyms.documents as documents

    (tmp_path / "small.pdf").write_bytes(_nested_pdf(2))
    assert "Hans Jensen" in pdf_text(tmp_path / "small.pdf")
    monkeypatch.setattr(documents, "MAX_PDF_OPERATORS", 2_000)
    (tmp_path / "deep.pdf").write_bytes(_nested_pdf(8))  # 65,536 drawings
    with pytest.raises(ValueError, match="page content"):
        pdf_text(tmp_path / "deep.pdf")


def test_a_large_form_counts_against_its_page(tmp_path, monkeypatch):
    pytest.importorskip("pypdf")
    import nyms.documents as documents

    monkeypatch.setattr(
        documents, "MAX_PDF_PAGE_CONTENT", 40
    )  # the page's own stream is 5
    (tmp_path / "f.pdf").write_bytes(_nested_pdf(1))
    with pytest.raises(ValueError, match="page content"):
        pdf_text(tmp_path / "f.pdf")


def test_a_deeply_nested_manifest_is_unreadable_not_a_crash(tmp_path):
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "a.md").write_text("Intet.")
    (tmp_path / "in" / "nyms-manifest.json").write_text("[" * 200_000)
    done = reidentify_tree(tmp_path / "in", tmp_path / "back", pseudonymiser=_nym())
    assert done["manifest"] == "unreadable"


@pytest.mark.parametrize(
    "text", ["_Hans_ Jensen ringede.", "*_Hans_* Jensen", "*Hans* _Jensen_"]
)
@pytest.mark.parametrize("strategy", ["brackets", "words", "hash"])
def test_emphasis_round_trips_with_every_token_strategy(text, strategy):
    from nyms.surrogates import KeyedHash, KeyedWords

    kwargs = {
        "brackets": {},
        "words": {"strategy": KeyedWords(b"k" * 32)},
        "hash": {"strategy": KeyedHash(b"k" * 32)},
    }
    nym = Pseudonymiser(
        "t", store={}, key=b"k" * 32, names=["Hans Jensen"], **kwargs[strategy]
    )
    out = nym.pseudonymise(text).text
    assert "Hans" not in out and "Jensen" not in out
    back = nym.reidentify(out)
    assert back.unmatched == [] and "Jensen" in back.text
