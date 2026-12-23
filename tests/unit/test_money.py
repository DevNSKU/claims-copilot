from decimal import Decimal
from random import Random

import pytest

from claims_copilot.domain.money import split_amount


@pytest.mark.parametrize(
    ("total", "shares", "expected"),
    [
        ("10000.00", ["70", "30"], ["7000.00", "3000.00"]),
        ("0.01", ["50", "50"], ["0.01", "0.00"]),
        ("100.00", ["33.33", "33.33", "33.34"], ["33.33", "33.33", "33.34"]),
        ("0.05", ["33.33", "33.33", "33.34"], ["0.02", "0.01", "0.02"]),
        ("9999999999.99", ["100"], ["9999999999.99"]),
    ],
)
def test_split(total: str, shares: list[str], expected: list[str]) -> None:
    parts = split_amount(Decimal(total), [Decimal(share) for share in shares])

    assert [str(part) for part in parts] == expected


def test_parts_always_add_up_and_stay_within_a_cent() -> None:
    random = Random(7)
    for _ in range(2000):
        cuts = sorted(random.sample(range(1, 10_000), random.randint(1, 5)))
        edges = [0, *cuts, 10_000]
        shares = [Decimal(b - a) / 100 for a, b in zip(edges, edges[1:], strict=False)]
        total = Decimal(random.randint(1, 10**12 - 1)) / 100

        parts = split_amount(total, shares)

        assert sum(parts) == total
        for part, share in zip(parts, shares, strict=True):
            assert abs(part - total * share / 100) < Decimal("0.01")


@pytest.mark.parametrize("shares", [["70", "20"], ["70", "40"], []])
def test_shares_must_total_100(shares: list[str]) -> None:
    with pytest.raises(ValueError, match="add up to 100"):
        split_amount(Decimal("10.00"), [Decimal(share) for share in shares])


@pytest.mark.parametrize("total", ["0", "-5.00", "10.005"])
def test_total_must_be_positive_whole_cents(total: str) -> None:
    with pytest.raises(ValueError, match="whole cents"):
        split_amount(Decimal(total), [Decimal("100")])
