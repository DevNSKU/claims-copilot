# Claims Copilot

An AI assistant for the insurer side of a property claim. It reads a claim document, extracts the key fields, finds the policy clauses that apply and cites them, and proposes approve, reject or request more information, with a split of the payment between payees. A human adjuster always makes the decision: a payment record is created only after they approve, and every step is written to an audit log.

All claims, people and policies in this repository are synthetic. Policy wording comes from public-domain sources or is written for this project.

## Status

Milestone 1 of 10: project setup.

## Development

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12.

```bash
uv sync
uv run pre-commit install
uv run ruff check && uv run ruff format --check && uv run mypy src && uv run pytest
```

## License

MIT
