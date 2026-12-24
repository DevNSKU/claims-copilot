# Claims Copilot

An AI assistant for the insurer side of a property claim. It reads a claim document, extracts the key fields, finds the policy clauses that apply and cites them, and proposes approve, reject or request more information, with a split of the payment between payees. A human adjuster always makes the decision: a payment record is created only after they approve, and every step is written to an audit log.

All claims, people and policies in this repository are synthetic. Policy wording comes from public-domain sources or is written for this project.

## Status

Milestones 3 and 4 of 10, in progress: claims are stored in PostgreSQL, with status rules, adjuster decisions, payment records, safe retries and a history of changes. Each claim has a readable number such as `CLM-1001` and a version that goes up on every change. One command starts the API and the database with demo claims. A claim can also start from an uploaded PDF or text file; the file is stored with the claim and can be downloaded again, and an AI can read it and fill in the details. If exactly the same file came in before, the new claim carries a warning with the number of the first claim that had it. It never fills in a detail that failed a check, and it leaves payment shares empty unless there is only one payee. Once a claim has a policy number, the policy is looked up, and the claim warns if there is no such policy or if it was not active on the day of the loss. Decisions are not in the API yet, and the policy wording cannot be searched yet. The code that reads claim documents and checks the AI's answers is written and tested with a fake AI; the connection to Claude is written but its accuracy has not been measured yet.

## Run it

Requires Docker.

```bash
docker compose up -d --build --wait
```

This starts PostgreSQL, creates the tables, adds six synthetic demo claims (one for each status) and 43 demo policies and starts the API. See them at http://localhost:8011/api/v1/claims. The API docs are at http://localhost:8011/docs, and http://localhost:8011/health shows whether the API can reach the database. Set `API_PORT` or `DB_PORT` if a port is already in use. To start a claim from a file, use `POST /api/v1/claims/upload` in the API docs with one of the PDFs in `data/claims`, such as `claim-003.pdf`. `POST /api/v1/claims/{claim_id}/extraction` then reads it and fills in the details. `GET /api/v1/policies/{policy_number}` shows the policy: its limit, deductible and dates. `claim-003.pdf` has an active policy, the policy number in `claim-005.pdf` does not exist, and the policy in `claim-009.pdf` ended before the loss. If a request may be sent twice, for example after a lost connection, add an `Idempotency-Key` header with a random value: a retry with the same key returns the first claim instead of making another. `GET /api/v1/claims/{claim_id}/document` downloads the original file. API errors are explained in [docs/errors.md](docs/errors.md).

### Choose who reads the documents

`LLM_PROVIDER` decides this, and each claim shows the reader in `extraction.model`:

- `demo` (the default) is free and works offline. It is not AI: it follows fixed rules for the wording of the letters in `data/claims`, and leaves out what it cannot read, such as "three days ago".
- `claude` uses the paid Claude API and sends it the text of the document, so use synthetic claims only. Compose passes `ANTHROPIC_API_KEY` from your shell to the API. If Claude cannot be used, the call returns `ai_unavailable`; it never falls back to the demo reader.

```bash
LLM_PROVIDER=claude docker compose up -d --build --wait
```

Stop it with `docker compose down`. Claims are kept in a Docker volume.

## Development

Requires [uv](https://docs.astral.sh/uv/), Python 3.12 and Docker.

```bash
uv sync
uv run pre-commit install
docker compose up -d --wait db
uv run alembic upgrade head
uv run python -m claims_copilot.seed
uv run fastapi dev src/claims_copilot/main.py
```

This serves the API at http://localhost:8000/docs and reloads on every change. The seed command adds the demo claims; running it again keeps existing claims as they are. PostgreSQL listens on port 5433. The password in `docker-compose.yml` is for local development only; set `DATABASE_URL` to use another database.

Run the checks:

```bash
uv run ruff check && uv run ruff format --check && uv run mypy src tests scripts && uv run pytest
```

`data/claims` has 40 synthetic claim emails (`.txt` and `.pdf`), each with the correct answers (`.json`), for measuring how well the AI reads a claim. `uv run python scripts/generate_claims.py` writes the same claims every time, and their policies in `src/claims_copilot/demo_policies.json`.

`uv run python scripts/score_extraction.py --count 3` lets Claude read some of these emails and marks its answers. It uses the paid Claude API, so it needs your own credentials: `ant auth login` or `ANTHROPIC_API_KEY` ([ant CLI](https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart)). The tests never call the real API.

Integration tests use a separate `claims_test` database and are skipped when PostgreSQL is not running.

## License

MIT
