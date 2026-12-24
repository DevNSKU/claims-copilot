import re
from importlib.resources import files

import pytest

from claims_copilot.rag.chunking import split_form

WORDING = files("claims_copilot").joinpath("policy_wording/HO-DEMO.md").read_text(encoding="utf-8")


def test_every_clause_is_kept_once_in_order() -> None:
    clauses = split_form(WORDING)

    assert [clause.section_id for clause in clauses] == re.findall(r"^### (\S+)", WORDING, re.M)
    assert len(clauses) == 32
    for clause in clauses:
        assert f"{clause.heading}\n{clause.text}\n" in WORDING


def test_a_clause_knows_where_it_belongs() -> None:
    [leaks] = [clause for clause in split_form(WORDING) if clause.section_id == "V.B"]

    assert leaks.heading_path == "V. Exclusions > Slow leaks and long-term seepage"
    assert leaks.kind == "exclusion"


@pytest.mark.parametrize(
    "wording",
    [
        "\n## I. One\n\n### I.A [limit] A\ntext\n\n### I.A [limit] A\ntext",
        "\n## I. One\n\n### II.A [limit] A\ntext",
        "\n## I. One\n\n### I.A [unknown] A\ntext",
        "\n## I. One\n\n### I.A A\ntext",
        "\n## I. One\n\n### I.A [limit] A\n",
    ],
)
def test_wording_that_would_lose_a_clause_is_refused(wording: str) -> None:
    with pytest.raises(ValueError):
        split_form(wording)
