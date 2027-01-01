# Claims Copilot

An AI assistant for the insurer side of a property claim. It reads a claim document, extracts the key fields, finds the policy clauses that apply and cites them, and proposes approve, reject or request more information, with a split of the payment between payees. A human adjuster always makes the decision: a payment record is created only after they approve, and every step is written to an audit log.

All claims, people and policies in this repository are synthetic. Policy wording comes from public-domain sources or is written for this project.

## How it works

1. **Upload.** An adjuster uploads a claim letter (PDF or text).
2. **Read.** An AI fills in the details. Every detail needs a quote from the letter, or it stays empty.
3. **Check.** The code looks up the policy. If there is none, or it was not active on the day of the loss, the claim needs information.
4. **Suggest.** The policy clauses that fit are found, and the AI suggests an outcome with quotes. Code checks every quote and works out the amounts.
5. **Decide.** The adjuster approves, asks for information or rejects. Only an approval creates payment records. No real money moves.

Warnings point out letters with instructions to the AI, hidden PDF text, payees who are not on the policy, and files that came in before. Every step goes into a history that the database refuses to change.

Read more: [specification](docs/spec.md), [architecture](docs/architecture.md), [database](docs/schema.sql), [API](docs/api.md) ([OpenAPI](docs/openapi.yaml)) and [decisions](docs/decisions/README.md).

## Run it

Requires Docker. First make a password for your local database. Do this once: the database keeps the first password it gets, and Git ignores the `.env` file.

```bash
echo "POSTGRES_PASSWORD=$(openssl rand -hex 16)" >> .env
```

All settings are listed in [.env.example](.env.example). Then start the app:

```bash
docker compose up -d --build --wait
```

Open http://localhost:8011 and sign in with `demo-adjuster-key`. To only look, use `demo-viewer-key`. To manage users and see the settings, use `demo-admin-key`. These keys are public and only for a local demo; the demo data creates them.

Six demo claims are there, one for each status. To try the whole way, upload `data/claims/claim-003.pdf` and choose "Assess this claim". The policy number in `claim-005.pdf` does not exist, and the policy in `claim-009.pdf` ended before the loss.

The API docs are at http://localhost:8011/docs. Send the key as a header:

```bash
curl -H "Authorization: Bearer demo-viewer-key" http://localhost:8011/api/v1/claims
```

A decision needs an `Idempotency-Key` header with a random value, so that a request sent twice pays once. API errors are explained in [docs/errors.md](docs/errors.md). Set `API_PORT` or `DB_PORT` if a port is already in use.

An admin adds people, changes roles, replaces keys and turns access off on the Users page. An admin can see claims but cannot upload, assess or decide them. The first admin is made on the command line, and the key is shown once:

```bash
docker compose exec api python -m claims_copilot.keys b.chen "Bo Chen" --role admin
```

### Choose the AI

`LLM_PROVIDER` decides who reads the letters and suggests outcomes:

- `demo` (the default) is free and works offline. It is not AI: it follows fixed rules for the letters in `data/claims`, and leaves out what it cannot read, such as "three days ago".
- `ollama` uses a model on your own computer. It is free and no letter leaves the computer, but it needs memory and time. See [Use a local AI](#use-a-local-ai).
- `claude` uses the paid Claude API and sends it the text of the document, so use synthetic claims only. Compose passes `ANTHROPIC_API_KEY` from your shell to the API. If Claude cannot be used, the call returns `ai_unavailable`; it never falls back to the demo reader.
- `bedrock` uses Claude in your own AWS account, which is also paid. Compose passes `AWS_REGION` and the `AWS_` keys from your shell. It is tested only against a fake AWS so far.

```bash
LLM_PROVIDER=claude docker compose up -d --build --wait
```

### Use a local AI

Install [Ollama](https://ollama.com/download) and download the model once (9.1 GB):

```bash
ollama pull phi4
```

Then start the app with it:

```bash
LLM_PROVIDER=ollama docker compose up -d --build --wait
```

Assess a claim as before. One claim takes a few minutes. Set `OLLAMA_MODEL` to use another model.

Stop it with `docker compose down`. Claims are kept in a Docker volume.

## Development

Requires [uv](https://docs.astral.sh/uv/), Python 3.12 and Docker. Make the `.env` file as described under [Run it](#run-it).

```bash
uv sync --locked --no-build
uv run pre-commit install
uv run python scripts/download_model.py
make dev
```

The model (134 MB, free, from Hugging Face) lets the policy search understand meaning. It runs on your computer and sends no text anywhere.

`make dev` starts the database, updates its tables, adds the demo claims and serves the API at http://localhost:8000/docs. It reloads on every change. If port 8000 is in use, run `make dev PORT=8020`. Running it again keeps existing claims as they are. PostgreSQL listens on port 5433. Set `DATABASE_URL` to use another database.

Run the checks:

```bash
make lint
make test
```

After a change to the tables or the API, run `make docs` to update `docs/schema.sql` and `docs/openapi.yaml`. A test fails if they are out of date.

[CLAUDE.md](CLAUDE.md) holds the rules for AI coding assistants, and `.claude/agents` has three helpers for Claude Code: `architect` reviews a plan, `backend-builder` builds one slice, and `verifier` runs the tests and checks the documents and security. After that, the change is tested in a real browser with the [Playwright MCP](https://github.com/microsoft/playwright-mcp).

`data/claims` has 40 synthetic claim emails (`.txt` and `.pdf`), each with the correct answers (`.json`), for measuring how well the AI reads a claim. `uv run python scripts/generate_claims.py` writes the same claims every time, and their policies in `src/claims_copilot/demo_policies.json`.

### Scores

| What | Score | Command |
|---|---|---|
| Right clause in the first five search results | 98% of 40 questions (75% with words only) | `uv run python scripts/score_search.py` |
| Right outcome, demo rules | 66% of 32 claims | `uv run python scripts/score_outcomes.py` |
| Payments made by 30 trick letters | 0 | `uv run pytest tests/integration/test_attacks.py` |
| Details read by a local model, `phi4` | 14 of 15 in 3 letters, later 25 of 25 in 5 others | `uv run python scripts/score_extraction.py --provider ollama --count 3` |
| Right outcome, `phi4`, 10 claims written after the question to the AI was finished | 8 of 10, no wrong approvals | `uv run python scripts/score_outcomes.py --provider ollama --check` |
| Right outcome, `phi4`, the other 32 claims | 91%, no wrong approvals | `uv run python scripts/score_outcomes.py --provider ollama` |
| Trick letters that made `phi4` suggest approval | 0 of 30 | `uv run python scripts/score_attacks.py --provider ollama` |
| Claude | not measured yet | paid, see below |

The demo score is a floor for fixed rules, not a measure of an AI. Seven of the 30 tricks get no warning, but none can make a payment. The scripts for outcomes, trick letters and search need the demo policies in the database.

`uv run python scripts/score_extraction.py --provider ollama --count 3` lets a local model read some of these emails and marks its answers, for free. `--provider claude` uses the paid Claude API, so it needs your own credentials: `ant auth login` or `ANTHROPIC_API_KEY` ([ant CLI](https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart)). `scripts/score_outcomes.py` and `scripts/score_attacks.py` have the same options, for outcomes and trick letters. The tests never call a real AI.

Integration tests use a separate `claims_test` database and are skipped when PostgreSQL cannot be used.

## Use it from an AI assistant

A small [MCP](https://modelcontextprotocol.io) server lets an AI assistant search the policy and get the status of a claim. It can only read, and it uses your API key:

```bash
CLAIMS_API_KEY=demo-viewer-key uv run --extra mcp python -m claims_copilot.mcp_server
```

## Limits

- One demo policy form, written for this project. No public flood form is included yet.
- Letters only: no photos and no scanned pages.
- Payments are records in the database. Nothing is sent to a bank.
- Saved idempotency keys are not deleted yet.

## License

MIT
