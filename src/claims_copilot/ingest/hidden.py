"""Find text in a PDF that a person cannot easily see: white, invisible or tiny."""

from io import BytesIO
from typing import Any

from pypdf import PdfReader

SMALLEST_READABLE = 4.0
INVISIBLE_MODE = 3
WHITE = {b"g": [1.0], b"rg": [1.0, 1.0, 1.0], b"k": [0.0, 0.0, 0.0, 0.0]}
SHOWS_TEXT = {b"Tj", b"TJ", b"'", b'"'}


class TextStyle:
    """Follows the drawing commands of a page and remembers if any shown text was hidden."""

    def __init__(self) -> None:
        self.size, self.mode, self.white = 12.0, 0, False
        self.saved: list[tuple[float, int, bool]] = []
        self.hidden = False

    def follow(self, operator: bytes, operands: Any, page: list[float], line: list[float]) -> None:
        if operator == b"q":
            self.saved.append((self.size, self.mode, self.white))
        elif operator == b"Q" and self.saved:
            self.size, self.mode, self.white = self.saved.pop()
        elif operator in WHITE:
            self.white = [float(value) for value in operands] == WHITE[operator]
        elif operator == b"Tr":
            self.mode = int(operands[0])
        elif operator == b"Tf":
            self.size = float(operands[1])
        elif operator in SHOWS_TEXT:
            height = abs(self.size * (line[3] or line[1]) * (page[3] or page[1]))
            unseen = self.white or self.mode == INVISIBLE_MODE or height < SMALLEST_READABLE
            self.hidden = self.hidden or (unseen and has_letters(operands))


def has_letters(operands: Any) -> bool:
    parts = operands[-1] if operands else []
    parts = parts if isinstance(parts, list) else [parts]
    return any(isinstance(part, (str, bytes)) and part.strip() for part in parts)


def has_hidden_text(content: bytes) -> bool:
    if not content.startswith(b"%PDF-"):
        return False
    style = TextStyle()
    for page in PdfReader(BytesIO(content)).pages:
        style.white, style.mode, style.saved = False, 0, []
        page.extract_text(visitor_operand_before=style.follow)
    return style.hidden
