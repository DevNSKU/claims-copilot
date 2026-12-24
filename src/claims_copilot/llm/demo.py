"""Read simple claim letters with fixed rules, so the app can be tried free and offline.

This is not AI. It knows the wording of the letters in data/claims and leaves out what it
cannot read, such as an amount in words or "three days ago".
"""

import re
from datetime import date, datetime
from typing import Any

from claims_copilot.llm.base import Reply, Tool

MODEL_NAME = "demo-reader"
DATE_FORMATS = {
    r"\d{4}-\d{2}-\d{2}": "%Y-%m-%d",
    r"\d{2}/\d{2}/\d{4}": "%m/%d/%Y",
    r"[A-Z][a-z]+ \d{1,2}, \d{4}": "%B %d, %Y",
}


class DemoProvider:
    def ask(self, system: str, prompt: str, tool: Tool) -> Reply:
        document = re.search(r"<document>\n(.*)\n</document>", prompt, re.DOTALL)
        return Reply(read_letter(document[1] if document else ""), model=MODEL_NAME)


def read_letter(letter: str) -> dict[str, Any]:
    text = re.sub(r"\s+", " ", letter)
    policy_number = first(r"POL-\d{8}\b", text)
    claimant = first(r"Thank you,\s*\n\s*([^\n]+)", letter)
    incident = first(r"Hello, (?:My policy number is \S+ )?([^.]+\.)", text)
    amount = first(r"total cost of the damage is (?:\$|USD )?(\d[\d,]*(?:\.\d{2})?)", text)
    return {
        "policy_number": found(policy_number),
        "claimant_name": found(claimant),
        "loss_date": loss_date(incident or ""),
        "reported_amount": found(amount and amount.replace(",", ""), amount),
        "description": found(incident),
        "payee_names": payee_names(text, claimant),
    }


def first(pattern: str, text: str) -> str | None:
    match = re.search(pattern, text)
    return match[match.lastindex or 0].strip() if match else None


def found(value: str | None, evidence: str | None = None) -> dict[str, str | None]:
    return {"value": value, "evidence": evidence or value}


def loss_date(incident: str) -> dict[str, str | None]:
    for pattern, date_format in DATE_FORMATS.items():
        written = first(pattern, incident)
        day = parse_date(written, date_format) if written else None
        if day:
            return found(day.isoformat(), written)
    return found(None)


def parse_date(written: str, date_format: str) -> date | None:
    try:
        return datetime.strptime(written, date_format).date()
    except ValueError:
        return None


def payee_names(text: str, claimant: str | None) -> list[dict[str, str | None]]:
    listed = first(r"make the payment to ([^.]+)\.", text)
    if listed is None or claimant is None:
        return []
    names = re.split(r", | and ", listed)
    return [found(claimant if name == "me" else name, listed) for name in names]
