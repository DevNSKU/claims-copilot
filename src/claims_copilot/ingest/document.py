"""Turn an uploaded file into plain text, after checking its size and type."""

import hashlib
from dataclasses import dataclass
from enum import StrEnum
from io import BytesIO

from pypdf import PdfReader
from pypdf.errors import DependencyError

from claims_copilot.domain.models import ClaimDocument, DocumentKind

MAX_BYTES = 5 * 1024 * 1024
MAX_PAGES = 50
MAX_CHARACTERS = 100_000


class DocumentProblem(StrEnum):
    TOO_LARGE = "too_large"
    WRONG_TYPE = "wrong_type"
    UNREADABLE = "unreadable"
    LOCKED = "locked"
    NO_TEXT = "no_text"


MESSAGES = {
    DocumentProblem.TOO_LARGE: (
        f"The file is too large. The limit is {MAX_BYTES // 1024**2} MB, {MAX_PAGES} pages "
        f"and {MAX_CHARACTERS:,} characters."
    ),
    DocumentProblem.WRONG_TYPE: "Only PDF and plain text files are accepted.",
    DocumentProblem.UNREADABLE: "The PDF is damaged and cannot be read.",
    DocumentProblem.LOCKED: "The PDF is protected. Send a copy without protection.",
    DocumentProblem.NO_TEXT: "No text was found. Scanned pages and photos cannot be read yet.",
}


class DocumentError(Exception):
    def __init__(self, problem: DocumentProblem) -> None:
        super().__init__(MESSAGES[problem])
        self.problem = problem


@dataclass(frozen=True)
class Upload:
    """A checked file with its text, ready to be saved."""

    document: ClaimDocument
    content: bytes
    text: str


@dataclass(frozen=True)
class StoredFile:
    """The original file of a claim, exactly as it was sent."""

    claim_number: str
    kind: DocumentKind
    content: bytes


def read_upload(filename: str | None, content: bytes) -> Upload:
    text = read_document(content)
    document = ClaimDocument(
        kind=document_kind(content),
        filename=clean_filename(filename),
        size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
    )
    return Upload(document, content, text)


def clean_filename(filename: str | None) -> str:
    """Keep only the last part of the name, for showing to people. It is never used as a path."""
    last_part = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    printable = "".join(character for character in last_part if character.isprintable())
    return printable.strip()[:200].strip() or "document"


def document_kind(content: bytes) -> DocumentKind:
    return DocumentKind.PDF if content.startswith(b"%PDF-") else DocumentKind.TEXT


def read_document(content: bytes) -> str:
    """Return the text of a PDF or plain text file, or raise DocumentError."""
    if len(content) > MAX_BYTES:
        raise DocumentError(DocumentProblem.TOO_LARGE)
    is_pdf = document_kind(content) == DocumentKind.PDF
    text = read_pdf(content) if is_pdf else read_plain_text(content)
    if not text.strip():
        raise DocumentError(DocumentProblem.NO_TEXT)
    if len(text) > MAX_CHARACTERS:
        raise DocumentError(DocumentProblem.TOO_LARGE)
    return text


def read_plain_text(content: bytes) -> str:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise DocumentError(DocumentProblem.WRONG_TYPE) from error
    if "\x00" in text:
        raise DocumentError(DocumentProblem.WRONG_TYPE)
    return text


def read_pdf(content: bytes) -> str:
    try:
        reader = PdfReader(BytesIO(content))
        if reader.is_encrypted:
            raise DocumentError(DocumentProblem.LOCKED)
        if len(reader.pages) > MAX_PAGES:
            raise DocumentError(DocumentProblem.TOO_LARGE)
        text = "\n".join(page.extract_text() for page in reader.pages)
        # A PDF can hold characters that PostgreSQL cannot store as text.
        return text.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")
    except DocumentError:
        raise
    except DependencyError as error:
        # Newer encryption needs an extra library, which is not installed.
        raise DocumentError(DocumentProblem.LOCKED) from error
    except Exception as error:
        # A damaged file can fail in many ways inside the PDF library.
        raise DocumentError(DocumentProblem.UNREADABLE) from error
