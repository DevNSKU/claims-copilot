# Contributing

1. Set up the project as described under Development in the [README](README.md).
2. Work on a branch and open a pull request into `main`.
3. Run the checks before you push:

```bash
uv run ruff check && uv run ruff format --check && uv run mypy src tests scripts && uv run pytest
```

Rules for this repository:

- Use synthetic claims, people and policies only. Never add real customer data.
- Tests must not call a paid service.
- No code path may create a payment without an adjuster's approval. `tests/integration/test_attacks.py` checks this.
- Explain larger choices in [docs/decisions](docs/decisions/README.md).
