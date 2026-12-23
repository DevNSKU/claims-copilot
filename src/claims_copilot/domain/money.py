"""Split a payment by share percentages so the parts always add up to the exact total."""

from collections.abc import Sequence
from decimal import Decimal

HUNDRED = Decimal("100")


def split_amount(total: Decimal, shares: Sequence[Decimal]) -> list[Decimal]:
    """Round every part down to the cent, then give the leftover cents to the largest remainders.

    On a tie, the earlier share gets the cent.
    """
    if sum(shares, Decimal("0")) != HUNDRED:
        raise ValueError("shares must add up to 100")
    total_cents = total * 100
    if total_cents != int(total_cents) or total <= 0:
        raise ValueError("total must be a positive amount in whole cents")

    exact = [total_cents * share / HUNDRED for share in shares]
    cents = [int(part) for part in exact]
    leftover = int(total_cents) - sum(cents)
    by_remainder = sorted(range(len(shares)), key=lambda i: exact[i] - cents[i], reverse=True)
    for i in by_remainder[:leftover]:
        cents[i] += 1
    return [Decimal(part).scaleb(-2) for part in cents]
