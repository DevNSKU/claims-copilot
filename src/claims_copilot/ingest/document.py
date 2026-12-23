"""Turn an uploaded file into plain text, after checking its size and type."""

from enum import StrEnum
from io import BytesIO

from pypdf import PdfReader
from pypdf.errors import DependencyError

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


def read_document(content: bytes) -> str:
    """Return the text of a PDF or plain text file, or raise DocumentError."""
    if len(content) > MAX_BYTES:
        raise DocumentError(DocumentProblem.TOO_LARGE)
    text = read_pdf(content) if content.startswith(b"%PDF-") else read_plain_text(content)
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
        return "\n".join(page.extract_text() for page in reader.pages)
    except DocumentError:
        raise
    except DependencyError as error:
        # Newer encryption needs an extra library, which is not installed.
        raise DocumentError(DocumentProblem.LOCKED) from error
    except Exception as error:
        # A damaged file can fail in many ways inside the PDF library.
        raise DocumentError(DocumentProblem.UNREADABLE) from error
