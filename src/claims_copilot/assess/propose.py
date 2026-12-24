"""Turn a claim, its policy and an AI's answer into a proposal for the adjuster."""

from collections.abc import Sequence

from claims_copilot.assess.coverage import ask_about_coverage
from claims_copilot.assess.guards import document_warnings, policy_checks, warning
from claims_copilot.domain.models import Claim
from claims_copilot.domain.policies import Clause, ClauseKind, Policy
from claims_copilot.domain.proposals import (
    Citation,
    Outcome,
    ProposalDraft,
    ProposalWarningCode,
    propose_split,
    work_out_amounts,
)
from claims_copilot.llm.base import LLMProvider
from claims_copilot.rag.search import ClauseSearch

ALWAYS_NEEDED = [
    ClauseKind.EXCLUSION,
    ClauseKind.DEFINITION,
    ClauseKind.LIMIT,
    ClauseKind.DEDUCTIBLE,
]


def clauses_for(claim: Claim, form_code: str, search: ClauseSearch) -> list[Clause]:
    """Search for coverage and conditions, but send every exclusion.

    A missed exclusion could lead to a wrong approval, and a policy form has only a few.
    """
    question = claim.description or ""
    return [
        *search.search(form_code, question, limit=5, kinds=[ClauseKind.COVERAGE]),
        *search.search(form_code, question, limit=3, kinds=[ClauseKind.CONDITION]),
        *search.of_kind(form_code, ALWAYS_NEEDED),
    ]


def propose(
    claim: Claim,
    policy: Policy,
    clauses: Sequence[Clause],
    provider: LLMProvider,
    document: str | None = None,
    hidden_text: bool = False,
) -> ProposalDraft:
    assert claim.reported_amount is not None
    answer = ask_about_coverage(claim, list(clauses), provider)
    amounts = work_out_amounts(claim.reported_amount, policy)
    outcome, reason, citations = answer.outcome, answer.reason, list(answer.citations)
    if outcome == Outcome.APPROVE and not amounts.payable:
        outcome = Outcome.REJECT
        reason = "The loss is covered, but it is not more than the deductible."
        citations += deductible_rule(clauses, citations)
    warnings = [
        *document_warnings(document or claim.description or "", claim, hidden_text),
        *policy_checks(claim, policy, amounts),
    ]
    if answer.dropped_quotes:
        message = "The AI quoted words that are not in the policy. Those quotes were removed."
        warnings.append(warning(ProposalWarningCode.QUOTE_NOT_IN_POLICY, message))
    return ProposalDraft(
        outcome=outcome,
        reason=reason,
        amounts=amounts,
        split=propose_split(claim, policy, amounts.payable),
        citations=citations,
        warnings=warnings,
        model=answer.model,
    )


def deductible_rule(clauses: Sequence[Clause], cited: Sequence[Citation]) -> list[Citation]:
    return [
        Citation(section_id=clause.section_id, heading=clause.heading, quote=clause.text)
        for clause in clauses
        if clause.kind == ClauseKind.DEDUCTIBLE
        and clause.section_id not in {citation.section_id for citation in cited}
    ]
