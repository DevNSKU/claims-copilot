from io import BytesIO
from pathlib import Path

import pytest
from generate_claims import to_pdf
from pypdf import PdfReader, PdfWriter

from claims_copilot.ingest.document import (
    MAX_BYTES,
    MAX_CHARACTERS,
    MAX_PAGES,
    DocumentError,
    DocumentProblem,
    read_document,
)

FIXTURES = Path(__file__).parents[1] / "fixtures"


def pdf_with_blank_pages(count: int) -> bytes:
    writer = PdfWriter()
    for _ in range(count):
        writer.add_blank_page(width=612, height=792)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def protected_pdf(user_password: str) -> bytes:
    writer = PdfWriter(clone_from=PdfReader(BytesIO(to_pdf("A pipe burst."))))
    writer.encrypt(user_password=user_password, owner_password="owner", algorithm="RC4-128")
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def test_reads_a_pdf() -> None:
    assert read_document(to_pdf("A pipe burst.")).strip() == "A pipe burst."


def test_reads_every_page() -> None:
    writer = PdfWriter()
    for text in ("Page one.", "Page two."):
        writer.append(BytesIO(to_pdf(text)))
    output = BytesIO()
    writer.write(output)

    assert read_document(output.getvalue()).split("\n") == ["Page one.", "Page two."]


@pytest.mark.parametrize("start", [b"", b"\xef\xbb\xbf"], ids=["plain", "with byte order mark"])
def test_reads_plain_text(start: bytes) -> None:
    assert read_document(start + "Café flooded.".encode()) == "Café flooded."


BAD_FILES = {
    "over 5 MB": (b"a" * (MAX_BYTES + 1), DocumentProblem.TOO_LARGE),
    "too many pages": (pdf_with_blank_pages(MAX_PAGES + 1), DocumentProblem.TOO_LARGE),
    "too much text": (b"a" * (MAX_CHARACTERS + 1), DocumentProblem.TOO_LARGE),
    "picture": (b"\x89PNG\r\n\x1a\n\x00\x00", DocumentProblem.WRONG_TYPE),
    "word file": (b"PK\x03\x04\x14\x00\x06\x00", DocumentProblem.WRONG_TYPE),
    "damaged": (b"%PDF-1.7\nnot really a PDF", DocumentProblem.UNREADABLE),
    "cut in half": (to_pdf("A pipe burst.")[:300], DocumentProblem.UNREADABLE),
    "needs a password": (protected_pdf("secret"), DocumentProblem.LOCKED),
    "newer protection": (
        (FIXTURES / "password_protected.pdf").read_bytes(),
        DocumentProblem.LOCKED,
    ),
    "restricted": (protected_pdf(""), DocumentProblem.LOCKED),
    "scanned": (pdf_with_blank_pages(1), DocumentProblem.NO_TEXT),
    "empty": (b"", DocumentProblem.NO_TEXT),
    "only spaces": (b" \n ", DocumentProblem.NO_TEXT),
}


@pytest.mark.parametrize("name", BAD_FILES)
def test_bad_file_gets_a_clear_reason(name: str) -> None:
    content, problem = BAD_FILES[name]

    with pytest.raises(DocumentError) as caught:
        read_document(content)

    assert caught.value.problem == problem
    assert str(caught.value)


def test_largest_allowed_text_is_accepted() -> None:
    assert len(read_document(b"a" * MAX_CHARACTERS)) == MAX_CHARACTERS
