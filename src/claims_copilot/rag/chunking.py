"""Split a policy form into its own numbered clauses, so every quote points to a real section."""

import re

from pydantic import Field

from claims_copilot.domain.models import DomainModel
from claims_copilot.domain.policies import ClauseKind

PART = re.compile(r"^## (?P<number>[IVXLC]+)\. (?P<title>.+)$")
CLAUSE = re.compile(r"^### (?P<id>(?P<part>[IVXLC]+)\.[A-Z]+) \[(?P<kind>[a-z]+)\] (?P<title>.+)$")
MAX_CHARACTERS = 2000


class ParsedClause(DomainModel):
    section_id: str
    heading: str
    heading_path: str
    kind: ClauseKind
    text: str = Field(min_length=1, max_length=MAX_CHARACTERS)


def split_form(wording: str) -> list[ParsedClause]:
    """Every clause once, in order. Wording with a repeated or misplaced number is refused."""
    part = {"number": "", "title": ""}
    clauses: list[ParsedClause] = []
    for block in re.split(r"\n(?=#{2,3} )", wording):
        first_line, _, body = block.strip().partition("\n")
        if match := PART.match(first_line):
            part = match.groupdict()
        elif match := CLAUSE.match(first_line):
            if match["part"] != part["number"]:
                raise ValueError(f"{match['id']} is not under part {match['part']}")
            clauses.append(
                ParsedClause(
                    section_id=match["id"],
                    heading=match["title"],
                    heading_path=f"{part['number']}. {part['title']} > {match['title']}",
                    kind=ClauseKind(match["kind"]),
                    text=re.sub(r"\s+", " ", body).strip(),
                )
            )
        elif first_line.startswith("##"):
            raise ValueError(f"Cannot read this heading: {first_line}")
    numbers = [clause.section_id for clause in clauses]
    if len(set(numbers)) != len(numbers):
        raise ValueError("Two clauses have the same number")
    return clauses
