from datetime import date
from decimal import Decimal
from typing import Any

from claims_copilot.domain.models import Claim, Payee, PayeeRole


def make_claim(**overrides: Any) -> Claim:
    values: dict[str, Any] = {
        "policy_number": "POL-12345678",
        "claimant_name": "Jordan Rivera",
        "loss_date": date(2026, 12, 1),
        "reported_amount": Decimal("12500.50"),
        "description": "Water damage to kitchen floor after a pipe burst.",
        "payees": [
            Payee(name="Jordan Rivera", role=PayeeRole.INSURED, share_percent=Decimal("66.67")),
            Payee(name="First Bank", role=PayeeRole.MORTGAGEE, share_percent=Decimal("33.33")),
        ],
    }
    return Claim(**(values | overrides))
