import re
from pathlib import Path

import write_schema

from claims_copilot.main import app

DOCS = Path(__file__).parents[2] / "docs"


def test_database_document_matches_the_tables() -> None:
    saved = write_schema.SCHEMA.read_text(encoding="utf-8")

    assert saved == write_schema.schema(), "Run: uv run python scripts/write_schema.py"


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
