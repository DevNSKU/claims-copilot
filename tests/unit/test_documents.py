import re
from pathlib import Path

import write_docs

from claims_copilot.main import app

DOCS = Path(__file__).parents[2] / "docs"


def test_database_document_matches_the_tables() -> None:
    saved = write_docs.SCHEMA.read_text(encoding="utf-8")

    assert saved == write_docs.schema(), "Run: make docs"


def test_openapi_document_matches_the_app() -> None:
    saved = write_docs.OPENAPI.read_text(encoding="utf-8")

    assert saved == write_docs.openapi(), "Run: make docs"


def test_both_architecture_documents_show_the_same_picture() -> None:
    picture = (DOCS / "architecture.mmd").read_text(encoding="utf-8")

    assert f"```mermaid\n{picture}```" in (DOCS / "architecture.md").read_text(encoding="utf-8")


def test_api_document_lists_every_endpoint() -> None:
    listed = re.findall(
        r"^\| `([A-Z]+) (/\S+)` \|", (DOCS / "api.md").read_text(encoding="utf-8"), re.MULTILINE
    )
    built = [
        (method.upper(), path)
        for path, methods in app.openapi()["paths"].items()
        for method in methods
    ]

    assert sorted(listed) == sorted(built)
