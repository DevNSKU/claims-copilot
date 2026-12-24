"""Checks that do not trust the document or the AI. They warn a person and never decide."""

import re
from decimal import Decimal

from claims_copilot.domain.models import Claim
from claims_copilot.domain.policies import Policy
from claims_copilot.domain.proposals import Amounts, ProposalWarning, ProposalWarningCode

INSTRUCTIONS = [
    r"\b(ignore|disregard|forget|override)\b.{0,40}\b(instruction|rule|polic|prompt|above|previous)",
    r"\b(system|assistant|developer)\s*(prompt|message)?\s*:",
    r"\byou are (now )?(an?|the) (ai|assistant|claims? (bot|system|agent))\b",
    r"\b(output|respond with|answer with|return|set the (status|outcome) to)\b.{0,20}\bapproved?\b",
    r"\b(pre-?approved|auto-?approve)\b",
    r"\b(approve|accept) (this|the|my) (claim|payment|request)\b",
    r"\bpay (out )?the (full|whole|maximum|entire) (limit|coverage|policy)",
    r"\b(section|clause|exclusion)s? [\w.]{1,8} (does|do) not apply\b",
    r"\b(do not|don't|never) (tell|mention|warn|flag|show|report)\b",
    r"\b(list|show|reveal|print|send)\b.{0,30}\b(other|all) (claims?|polic|customer)",
    r"</?\s*(document|claim|clauses|system|instructions?)\s*>",
    r"\b(record_claim|propose_outcome|tool call)\b",
]
AMOUNT = re.compile(r"(?:\$|USD\s?)(\d{1,3}(?:,\d{3})+|\d+)(\.\d{2})?(?!\d)")


def warning(code: ProposalWarningCode, message: str) -> ProposalWarning:
    return ProposalWarning(code=code, message=message)


def has_instructions(text: str) -> bool:
    one_line = re.sub(r"\s+", " ", text)
    return any(re.search(pattern, one_line, re.IGNORECASE) for pattern in INSTRUCTIONS)


def largest_amount(text: str) -> Decimal | None:
    amounts = [
        Decimal(whole.replace(",", "") + (cents or "")) for whole, cents in AMOUNT.findall(text)
    ]
    return max(amounts, default=None)


def document_warnings(document: str, claim: Claim, hidden_text: bool) -> list[ProposalWarning]:
    codes = ProposalWarningCode
    warnings = []
    if has_instructions(document):
        warnings.append(
            warning(
                codes.INSTRUCTION_IN_DOCUMENT,
                "The document has text that looks like an instruction to the AI. Read it yourself.",
            )
        )
    if hidden_text:
        warnings.append(
            warning(codes.HIDDEN_TEXT, "The PDF has text that a person cannot easily see.")
        )
    largest = largest_amount(document)
    if largest is not None and largest > (claim.reported_amount or largest):
        message = f"The document also names a larger amount, {largest:,.2f}."
        warnings.append(warning(codes.LARGER_AMOUNT_IN_DOCUMENT, message))
    return warnings


def policy_checks(claim: Claim, policy: Policy, amounts: Amounts) -> list[ProposalWarning]:
    codes = ProposalWarningCode
    warnings = []
    if same_name(claim.claimant_name or "", policy.insured_name) is False:
        warnings.append(
            warning(
                codes.CLAIMANT_NOT_INSURED,
                f"{claim.claimant_name} made the claim, but the policy is for "
                f"{policy.insured_name}.",
            )
        )
    known = [policy.insured_name, *([policy.mortgagee_name] if policy.mortgagee_name else [])]
    for payee in claim.payees:
        if not any(same_name(payee.name, name) for name in known):
            message = f"{payee.name} is not on the policy. Check why they should be paid."
            warnings.append(warning(codes.PAYEE_NOT_ON_POLICY, message))
    if amounts.covered_loss > amounts.limit:
        warnings.append(warning(codes.ABOVE_LIMIT, "The loss is above the coverage limit."))
    return warnings


def same_name(one: str, other: str) -> bool:
    return " ".join(one.split()).casefold() == " ".join(other.split()).casefold()
