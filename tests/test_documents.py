"""Text out of a .docx, and a .docx inside a folder run."""

import zipfile

import pytest

from nyms.core import Pseudonymiser
from nyms.documents import docx_text
from nyms.tree import pseudonymise_tree

NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _part(body, tag="document"):
    return f"<w:{tag} {NS}>{body}</w:{tag}>"


def _p(*runs):
    return "<w:p>" + "".join(f"<w:r><w:t>{r}</w:t></w:r>" for r in runs) + "</w:p>"


def _docx(path, **parts):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        for name, xml in parts.items():
            z.writestr(f"word/{name}.xml", xml)
        z.writestr("docProps/core.xml", "<c>Secret Author</c>")
    return path


def test_every_text_part_comes_out_and_nothing_else(tmp_path):
    body = (
        _p("Han", "s Jen", "sen")  # a name split over runs
        + "<w:tbl><w:tr><w:tc>"
        + _p("in a cell")
        + "</w:tc></w:tr></w:tbl>"
        + "<w:p><w:r><w:t>a</w:t><w:tab/><w:t>b</w:t></w:r></w:p>"
        + "<w:p><w:del><w:r><w:delText>removed</w:delText></w:r></w:del></w:p>"
    )
    path = _docx(
        tmp_path / "a.docx",
        comments=_part(_p("a comment"), "comments"),
        document=_part(f"<w:body>{body}</w:body>"),
        header1=_part(_p("the header"), "hdr"),
        footnotes=_part(_p("a footnote"), "footnotes"),
    )
    assert docx_text(path).split("\n") == [
        "the header",
        "Hans Jensen",
        "in a cell",
        "a\tb",
        "",
        "a footnote",
        "a comment",
        "",
    ]


@pytest.mark.parametrize(
    "xml",
    ['<!DOCTYPE d [<!ENTITY a "b">]><d>&a;</d>', "<not closed", None],
)
def test_what_is_not_a_readable_document_is_refused_without_its_name(tmp_path, xml):
    path = tmp_path / "Hans Jensen.docx"
    if xml is None:
        path.write_bytes(b"not a zip")
    else:
        _docx(path, document=xml)
    with pytest.raises(ValueError, match="not a readable") as caught:
        docx_text(path)
    assert "Hans" not in str(caught.value) and caught.value.__suppress_context__


def test_in_a_folder_run_it_becomes_pseudonymised_text(tmp_path):
    _docx(
        tmp_path / "in" / "Hans Jensen.docx",
        document=_part("<w:body>" + _p("Dear Hans Jensen") + "</w:body>"),
    )
    (tmp_path / "in" / "broken.docx").write_bytes(b"x")
    nym = Pseudonymiser("t", names=["Hans Jensen"], store={}, key=b"k" * 32)
    result = pseudonymise_tree(tmp_path / "in", tmp_path / "out", pseudonymiser=nym)
    written = tmp_path / "out" / "[PERSON_1].docx.txt"
    assert written.read_text() == "Dear [PERSON_1]\n"
    assert result["left_out"] == 1
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == [
        "[PERSON_1].docx.txt",
        "nyms-manifest.json",
    ]


def test_extraction_can_be_switched_off(tmp_path):
    _docx(tmp_path / "in" / "a.docx", document=_part("<w:body/>"))
    nym = Pseudonymiser("t", store={}, key=b"k" * 32)
    result = pseudonymise_tree(
        tmp_path / "in", tmp_path / "out", pseudonymiser=nym, extractors={}
    )
    assert result["left_out"] == 1 and result["files"] == []


def test_what_stands_between_words_keeps_them_apart(tmp_path):
    mc = 'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'
    run = "<w:r><w:t>{}</w:t></w:r>".format
    body = (
        f"<w:p>{run('Contact')}<w:r><w:ptab/></w:r>{run('Mette')}</w:p>"
        f"<w:p>{run('Tel')}<w:r><w:sym/></w:r>{run('Mette')}</w:p>"
        f"<w:p><w:r><w:ruby><w:rt>{run('reading')}</w:rt>"
        f"<w:rubyBase>{run('base')}</w:rubyBase></w:ruby></w:r></w:p>"
        f"<w:p><mc:AlternateContent {mc}><mc:Choice>{run('once')}</mc:Choice>"
        f"<mc:Fallback>{run('once')}</mc:Fallback></mc:AlternateContent></w:p>"
    )
    path = _docx(tmp_path / "a.docx", document=_part(f"<w:body>{body}</w:body>"))
    assert docx_text(path) == "Contact\tMette\nTel Mette\nbase\nonce\n"


def test_a_document_type_is_refused_in_any_encoding(tmp_path):
    xml = '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE d [<!ENTITY a "b">]><d>&a;</d>'
    path = _docx(tmp_path / "a.docx", document=xml.encode("utf-16"))
    with pytest.raises(ValueError):
        docx_text(path)


@pytest.mark.parametrize("limit", ["MAX_UNPACKED_BYTES", "MAX_PARAGRAPHS", "MAX_PARTS"])
def test_a_document_beyond_the_limits_is_refused(tmp_path, monkeypatch, limit):
    import nyms.documents

    path = _docx(tmp_path / "a.docx", document=_part(_p("a") + _p("b")))
    monkeypatch.setattr(nyms.documents, limit, 0)
    with pytest.raises(ValueError):
        docx_text(path)


# -- #65: Strict Open XML, and tab-stop definitions ---------------------------------------

STRICT_NS = 'xmlns:w="http://purl.oclc.org/ooxml/wordprocessingml/main"'


def test_a_strict_open_xml_docx_is_read_not_emptied(tmp_path):
    body = "<w:body>" + _p("Hans Jensen") + "</w:body>"
    path = _docx(
        tmp_path / "s.docx", document=f"<w:document {STRICT_NS}>{body}</w:document>"
    )
    assert docx_text(path) == "Hans Jensen\n"


def test_tab_stop_definitions_are_not_tabs(tmp_path):
    p = (
        '<w:p><w:pPr><w:tabs><w:tab w:val="left" w:pos="720"/>'
        '<w:tab w:val="left" w:pos="1440"/></w:tabs></w:pPr>'
        "<w:r><w:rPr><w:b/></w:rPr><w:t>Hans Jensen</w:t></w:r></w:p>"
    )
    path = _docx(tmp_path / "t.docx", document=_part(f"<w:body>{p}</w:body>"))
    assert docx_text(path) == "Hans Jensen\n"
