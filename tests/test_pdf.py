"""PDF text layers, read one way (nyms#6). The PDFs are written here, by hand, so no fixture
file and no PDF writer is needed; the reader (``pypdf``, the ``pdf`` extra) is skipped
when absent."""

import os
import sys

import pytest

from nyms import documents
from nyms.core import Pseudonymiser
from nyms.documents import pdf_text
from nyms.tree import pseudonymise_tree


def _pdf(path, *pages: list[str]) -> None:
    """A minimal PDF whose pages show *pages* (one list of lines each) in Helvetica."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", None]
    kids = []
    font = 3
    objects.append(
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )
    for lines in pages:
        ops = (
            "BT /F1 12 Tf 72 720 Td 14 TL "
            + " ".join(
                "("
                + line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
                + ") '"
                for line in lines
            )
            + " ET"
        )
        stream = ops.encode("cp1252")
        objects.append(
            (
                f"<< /Length {len(stream)} >>\nstream\n".encode()
                + stream
                + b"\nendstream"
            )
        )
        content = len(objects)
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font} 0 R >> >> /Contents {content} 0 R >>"
        )
        kids.append(len(objects))
    objects[1] = (
        f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>"
    )
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        body = obj if isinstance(obj, bytes) else obj.encode()
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(out))


pypdf = pytest.importorskip("pypdf")


def test_the_text_of_every_page_comes_out_in_order(tmp_path):
    _pdf(
        tmp_path / "a.pdf",
        ["Sagen om Hans Jensen", "Nørregade 4"],
        ["Side to: Søren Ågård"],
    )
    text = pdf_text(tmp_path / "a.pdf")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    assert lines == ["Sagen om Hans Jensen", "Nørregade 4", "Side to: Søren Ågård"], (
        text
    )


def test_in_a_folder_run_a_pdf_becomes_pseudonymised_text(tmp_path):
    _pdf(tmp_path / "in" / "Hans Jensen.pdf", ["Dear Hans Jensen"])
    (tmp_path / "in" / "broken.pdf").write_bytes(b"%PDF-1.4 not really")
    nym = Pseudonymiser("t", names=["Hans Jensen"], store={}, key=b"k" * 32)
    result = pseudonymise_tree(tmp_path / "in", tmp_path / "out", pseudonymiser=nym)
    written = tmp_path / "out" / "[PERSON_1].pdf.txt"
    assert "Hans" not in written.read_text() and "[PERSON_1]" in written.read_text()
    assert result["left_out"] == 1
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == [
        "[PERSON_1].pdf.txt",
        "nyms-manifest.json",
    ]


@pytest.mark.parametrize("data", [b"", b"x", b"%PDF-1.4\n%%EOF\n", b"PK\x03\x04 a zip"])
def test_what_is_not_a_readable_pdf_is_refused_without_its_name(tmp_path, data):
    path = tmp_path / "Hans Jensen.pdf"
    path.write_bytes(data)
    with pytest.raises(ValueError) as e:
        pdf_text(path)
    assert "Hans" not in str(e.value)


def test_a_pdf_beyond_the_page_limit_is_refused(tmp_path, monkeypatch):
    _pdf(tmp_path / "a.pdf", ["one"], ["two"])
    monkeypatch.setattr(documents, "MAX_PDF_PAGES", 1)
    with pytest.raises(ValueError, match="^too many pages$"):
        pdf_text(tmp_path / "a.pdf")


def test_a_pdf_beyond_the_content_budget_is_refused_before_any_text_is_read(
    tmp_path, monkeypatch
):
    _pdf(tmp_path / "a.pdf", ["one"], ["two"])
    monkeypatch.setattr(documents, "MAX_PDF_CONTENT_BYTES", 10)
    with pytest.raises(ValueError, match="^too much page content$"):
        pdf_text(tmp_path / "a.pdf")


def test_a_pdf_that_takes_too_long_is_refused(tmp_path, monkeypatch):
    _pdf(tmp_path / "a.pdf", ["one"], ["two"])
    monkeypatch.setattr(documents, "MAX_PDF_SECONDS", -1.0)
    with pytest.raises(ValueError, match="^too slow to read$"):
        pdf_text(tmp_path / "a.pdf")


def test_no_package_in_the_working_directory_or_environment_stands_in_for_the_reader(
    tmp_path, monkeypatch
):
    _pdf(tmp_path / "a.pdf", ["Hello"])
    decoy = tmp_path / "decoy" / "nyms"
    decoy.mkdir(parents=True)
    shadow = "import sys\nsys.stdout.write('SHADOW')\nsys.exit(0)\n"
    for name in ("__init__.py", "_pdf_child.py", "pypdf.py"):
        (decoy / name).write_text(shadow)
    (decoy.parent / "pypdf.py").write_text(shadow)
    (decoy.parent / "json.py").write_text(shadow)  # the bootstrap's first import
    (decoy.parent / "importlib").mkdir()
    (decoy.parent / "importlib" / "__init__.py").write_text(shadow)
    monkeypatch.chdir(decoy.parent)
    monkeypatch.setenv("PYTHONPATH", str(decoy.parent))
    monkeypatch.setenv("PYTHONINSPECT", "1")
    assert pdf_text(tmp_path / "a.pdf") == "Hello\n"


def test_a_program_that_is_not_the_reader_is_a_refusal_not_text(tmp_path, monkeypatch):
    _pdf(tmp_path / "a.pdf", ["Hello"])
    if os.name == "posix":  # a program that is not Python, and exits 0
        monkeypatch.setattr(sys, "executable", "/bin/echo")
        with pytest.raises(ValueError, match="^not a readable .pdf file$"):
            pdf_text(tmp_path / "a.pdf")
    monkeypatch.setattr(sys, "executable", "")
    with pytest.raises(ValueError, match="no Python"):
        pdf_text(tmp_path / "a.pdf")


def test_a_path_object_on_sys_path_does_not_break_the_reader(tmp_path, monkeypatch):
    _pdf(tmp_path / "a.pdf", ["Hello"])
    monkeypatch.setattr(sys, "path", [*sys.path, tmp_path, b"/bytes"])
    assert pdf_text(tmp_path / "a.pdf") == "Hello\n"


def test_the_file_name_never_reaches_the_command_line(tmp_path, monkeypatch):
    import subprocess

    path = tmp_path / "Hans Jensen.pdf"
    _pdf(path, ["Hello"])
    seen = []
    real = subprocess.run

    def spy(args, **kw):
        seen.append(args)
        return real(args, **kw)

    monkeypatch.setattr(subprocess, "run", spy)
    assert pdf_text(path) == "Hello\n"
    assert seen and not any("Hans" in a for a in seen[0]), seen


def test_the_child_reads_with_the_memory_cap(tmp_path, monkeypatch):
    if os.name != "posix":
        pytest.skip("the address-space cap is POSIX only")
    _pdf(tmp_path / "a.pdf", ["Hello"])
    monkeypatch.setattr(documents, "MAX_PDF_MEMORY_BYTES", 16 * 1024 * 1024)
    # too little memory even to load the reader
    with pytest.raises(
        ValueError, match="^(no usable PDF reader|not a readable .pdf file)$"
    ):
        pdf_text(tmp_path / "a.pdf")


def test_an_old_pypdf_is_not_used(monkeypatch):
    monkeypatch.setattr(documents.metadata, "version", lambda name: "5.9.0")
    assert ".pdf" not in documents._extractors()
    monkeypatch.setattr(documents.metadata, "version", lambda name: "6.0.0")
    assert ".pdf" in documents._extractors()


def test_without_pypdf_a_pdf_is_left_out_not_read(tmp_path, monkeypatch):
    monkeypatch.setattr(documents, "find_spec", lambda name, *a: None)
    assert ".pdf" not in documents._extractors()
    _pdf(tmp_path / "in" / "a.pdf", ["Hans Jensen"])
    nym = Pseudonymiser("t", store={}, key=b"k" * 32)
    result = pseudonymise_tree(
        tmp_path / "in",
        tmp_path / "out",
        pseudonymiser=nym,
        extractors=documents._extractors(),
    )
    assert result["left_out"] == 1 and result["files"] == []
