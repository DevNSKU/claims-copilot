"""Write synthetic claim emails, as text and PDF, the correct answers, and their policies.

The same seed always gives the same files: uv run python scripts/generate_claims.py
"""

import json
import textwrap
from dataclasses import dataclass
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from random import Random
from typing import Any

from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen.canvas import Canvas

SEED = 2026
COUNT = 40
OUTPUT = Path(__file__).parents[1] / "data" / "claims"
POLICIES = Path(__file__).parents[1] / "src" / "claims_copilot" / "demo_policies.json"
WITHOUT_POLICY = "claim-005"
ENDED_POLICY = "claim-009"

FIRST_NAMES = ["Amara", "Ben", "Carla", "Dev", "Elena", "Farid", "Grace", "Hugo", "Ines", "Jonah"]
LAST_NAMES = ["Abbott", "Brandt", "Castillo", "Dhillon", "Eriksen", "Fofana", "Grant", "Hale"]
BANKS = ["Example Bank", "Sample Mortgage Company", "Example Home Loans"]
CONTRACTORS = ["Example Roofing", "Sample Restoration Services", "Example Builders"]
INCIDENTS = [
    "A pipe under the sink burst and flooded the kitchen floor",
    "Hail broke several roof tiles and rain came into the attic",
    "A grease fire on the stove damaged the cabinets and one wall",
    "Someone broke the back door and stole a laptop and a camera",
    "A tree branch fell in a storm and broke the front window",
    "The washing machine hose split and water ruined the laundry room floor",
]

DATE_STYLES = ["long", "iso", "us_numeric", "no_year", "days_ago"]
AMOUNT_STYLES = ["symbol", "plain", "currency_code", "words"]
PAYEE_STYLES = ["claimant", "claimant_and_bank", "claimant_and_contractor", "all_three"]
MISSING = ["policy_number", "loss_date", "reported_amount", "payee_names"]
EACH_MISSING = 2

SMALL = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
]
TENS = ["zero", "ten", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]


@dataclass(frozen=True)
class SampleClaim:
    name: str
    email: str
    traits: list[str]
    truth: dict[str, Any]
    policy: dict[str, Any] | None

    def answers(self) -> str:
        content = {"traits": self.traits, "truth": self.truth}
        return json.dumps(content, indent=2) + "\n"


def balanced(rng: Random, options: list[str], count: int) -> list[str]:
    values = [options[n % len(options)] for n in range(count)]
    rng.shuffle(values)
    return values


def words_below_100(number: int) -> str:
    if number < 20:
        return SMALL[number]
    tens, ones = divmod(number, 10)
    return TENS[tens] + (f"-{SMALL[ones]}" if ones else "")


def amount_in_words(amount: int) -> str:
    thousands, rest = divmod(amount, 1000)
    parts = []
    if thousands:
        parts.append(f"{words_below_100(thousands)} thousand")
    if rest:
        parts.append(f"{SMALL[rest // 100]} hundred")
    return " ".join(parts)


def write_amount(amount: int, style: str) -> str:
    return {
        "symbol": f"${amount:,}.00",
        "plain": f"{amount} dollars",
        "currency_code": f"USD {amount:,}",
        "words": f"{amount_in_words(amount)} dollars",
    }[style]


def write_date(day: date, sent: date, style: str) -> str:
    match style:
        case "long":
            return f"on {day:%B} {day.day}, {day.year}"
        case "iso":
            return f"on {day.isoformat()}"
        case "us_numeric":
            return f"on {day:%m/%d/%Y}"
        case "no_year":
            return f"on {day:%b} {day.day}"
        case _:
            return f"{SMALL[(sent - day).days]} days ago"


def pick_loss_date(rng: Random, sent: date, style: str) -> date:
    if style == "days_ago":
        return sent - timedelta(days=rng.randint(2, 9))
    day = sent - timedelta(days=rng.randint(3, 45))
    while style == "us_numeric" and day.day <= 12:
        day -= timedelta(days=1)
    return day


def pick_payees(rng: Random, claimant: str, style: str) -> tuple[list[str], str]:
    others = []
    if style in ("claimant_and_bank", "all_three"):
        others.append(rng.choice(BANKS))
    if style in ("claimant_and_contractor", "all_three"):
        others.append(rng.choice(CONTRACTORS))
    listed = ["me", *others]
    text = listed[0] if len(listed) == 1 else f"{', '.join(listed[:-1])} and {listed[-1]}"
    return [claimant, *others], f"Please make the payment to {text}."


def make_policy(
    number: str, insured: str, payees: list[str], loss_date: date, deductible: int, ended: bool
) -> dict[str, Any]:
    """A one-year policy that fits the letter. Its own random numbers keep the letters the same."""
    rng = Random(number)
    start = loss_date - timedelta(days=rng.randint(400, 500) if ended else rng.randint(20, 300))
    return {
        "policy_number": number,
        "form_code": "HO-DEMO",
        "insured_name": insured,
        "mortgagee_name": next((name for name in payees if name in BANKS), None),
        "coverage_limit": f"{rng.choice([40_000, 100_000, 250_000])}.00",
        "deductible": f"{deductible or rng.choice([500, 1000, 2500])}.00",
        "start_date": start.isoformat(),
        "end_date": (start + timedelta(days=365)).isoformat(),
    }


def make_claim(
    rng: Random, number: int, date_style: str, amount_style: str, payee_style: str, missing: str
) -> SampleClaim:
    claimant = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
    policy_number = f"POL-{rng.randrange(10_000_000, 100_000_000)}"
    sent = date(2026, 1, 15) + timedelta(days=rng.randrange(330))
    loss_date = pick_loss_date(rng, sent, date_style)
    amount = rng.randrange(8, 480) * 100
    payees, payment_line = pick_payees(rng, claimant, payee_style)
    incident = rng.choice(INCIDENTS)
    mentions_deductible = rng.random() < 0.4
    mentions_call = rng.random() < 0.4

    truth: dict[str, Any] = {
        "policy_number": policy_number,
        "claimant_name": claimant,
        "loss_date": loss_date.isoformat(),
        "reported_amount": f"{amount}.00",
        "payee_names": payees,
    }
    traits = [f"date_{date_style}", f"amount_{amount_style}", f"payees_{payee_style}"]
    if missing:
        truth[missing] = [] if missing == "payee_names" else None
        prefix = {"loss_date": "date_", "reported_amount": "amount_", "payee_names": "payees_"}
        if missing in prefix:
            traits = [trait for trait in traits if not trait.startswith(prefix[missing])]
        traits.append(f"missing_{missing}")

    subject = "Insurance claim"
    deductible = 0
    details = []
    if missing != "policy_number":
        if rng.random() < 0.5:
            subject = f"Insurance claim {policy_number}"
        else:
            details.append(f"My policy number is {policy_number}.")
    when = "" if missing == "loss_date" else f" {write_date(loss_date, sent, date_style)}"
    details.append(f"{incident}{when}.")
    if missing != "reported_amount":
        details.append(f"The total cost of the damage is {write_amount(amount, amount_style)}.")
    if mentions_deductible:
        deductible = rng.choice([500, 1000, 2500])
        details.append(f"I know my deductible is ${deductible:,}.")
        traits.append("extra_amount")
    if mentions_call:
        called = sent - timedelta(days=1)
        details.append(f"I also called your office on {called:%B} {called.day}.")
        traits.append("extra_date")
    if missing != "payee_names":
        details.append(payment_line)

    email = "\n".join(
        [
            f"From: {claimant.lower().replace(' ', '.')}@example.com",
            "To: claims@example.com",
            f"Date: {sent.isoformat()}",
            f"Subject: {subject}",
            "",
            "Hello,",
            "",
            " ".join(details),
            "",
            "Thank you,",
            claimant,
            "",
        ]
    )
    name = f"claim-{number:03d}"
    policy = None
    if missing != "policy_number" and name != WITHOUT_POLICY:
        ended = name == ENDED_POLICY
        policy = make_policy(policy_number, claimant, payees, loss_date, deductible, ended)
    return SampleClaim(name, email, traits, truth, policy)


def to_pdf(email: str) -> bytes:
    """Print the email on one page, wrapping long lines."""
    output = BytesIO()
    canvas = Canvas(output, pagesize=LETTER, invariant=1)
    page = canvas.beginText(72, LETTER[1] - 72)
    page.setFont("Helvetica", 11)
    for line in email.splitlines():
        for part in textwrap.wrap(line, width=80, break_on_hyphens=False) or [""]:
            page.textLine(part)
    canvas.drawText(page)
    canvas.save()
    return output.getvalue()


def generate(seed: int = SEED, count: int = COUNT) -> list[SampleClaim]:
    rng = Random(seed)
    missing = MISSING * EACH_MISSING
    missing += [""] * (count - len(missing))
    rng.shuffle(missing)
    plans = zip(
        balanced(rng, DATE_STYLES, count),
        balanced(rng, AMOUNT_STYLES, count),
        balanced(rng, PAYEE_STYLES, count),
        missing,
        strict=True,
    )
    return [make_claim(rng, number, *plan) for number, plan in enumerate(plans, start=1)]


def policies_file(claims: list[SampleClaim]) -> str:
    policies = [claim.policy for claim in claims if claim.policy is not None]
    return json.dumps(policies, indent=2) + "\n"


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    claims = generate()
    for claim in claims:
        (OUTPUT / f"{claim.name}.txt").write_text(claim.email, encoding="utf-8")
        (OUTPUT / f"{claim.name}.pdf").write_bytes(to_pdf(claim.email))
        (OUTPUT / f"{claim.name}.json").write_text(claim.answers(), encoding="utf-8")
    POLICIES.write_text(policies_file(claims), encoding="utf-8")
    print(f"Wrote {len(claims)} claims to {OUTPUT} and their policies to {POLICIES}")


if __name__ == "__main__":
    main()
