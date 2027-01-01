# Claims Copilot

An AI assistant for insurance claims, from letter to approved payment. A human adjuster always decides.

## Read first

Read these before you change the architecture, the database or the API:

- `docs/spec.md`: what the app must do, and the rules that must never break
- `docs/architecture.mmd`: the parts and how they connect. `docs/architecture.md` explains them
- `docs/schema.sql`: the database
- `docs/openapi.yaml`: every endpoint and field. `docs/api.md` explains how they fit together

If a change does not fit these documents, say so before writing code.

## Stack

Python 3.12, FastAPI, Pydantic v2, SQLAlchemy, Alembic, PostgreSQL 17 with pgvector, Docker Compose, pytest, ruff, mypy (strict), uv.

## Where code goes

All code is in `src/claims_copilot`:

| Folder | Holds |
|---|---|
| `api` | REST endpoints. Keep them thin: check the input, call a service or the database layer, return the answer |
| `web` | Pages, also thin |
| `domain` | Models and rules. No database, no AI |
| `ingest`, `rag`, `assess` | Services: read a letter, search the policy, make a suggestion |
| `llm` | One file per AI provider |
| `db` | Tables, and everything that reads or writes them |
| `config.py` | Settings. List new ones in `.env.example` |

## Commands

| Command | Does |
|---|---|
| `make dev` | Start the database and the API with reload, on port 8000. Another port: `make dev PORT=8020` |
| `make up` | Start everything in Docker, on port 8011 |
| `make test` | Run all tests |
| `make lint` | Run ruff and mypy |
| `make docs` | Write `docs/schema.sql` and `docs/openapi.yaml` from the code |

Run `make lint` and `make test` after every code change. Skipped integration tests mean that PostgreSQL is not running: start it with `docker compose up -d --wait db`.

## Rules

- Only a person approves a claim. No code path may create a payment without an approval.
- Code works out money, with `Decimal`. The AI never does.
- Change tables with a new Alembic migration. Never edit a migration that is on `main`.
- Do not edit `docs/schema.sql` or `docs/openapi.yaml` by hand. Run `make docs`.
- Tests must not call a paid service. Ask before running anything that costs money.
- Use synthetic claims, people and policies only. Never commit secrets.
- Work on a branch and open a pull request. A person merges it.

## Workflow

1. Update `docs/spec.md` if the app must do something new.
2. `architect` reviews the plan.
3. `backend-builder` builds one slice with its tests.
4. `verifier` runs the tests and checks the documents and security.
5. Test the change in a real browser with the Playwright MCP, as described below. Fix what it finds, add a test for it, and repeat steps 4 and 5.
6. Open a pull request. A person reviews and merges it.

## Browser test

Use a throwaway copy, never the local database of the developer:

```bash
API_PORT=8046 DB_PORT=5472 docker compose -p claims-ui-test up -d --build --wait
docker compose -p claims-ui-test down -v
```

1. Sign in as each role with the demo keys from the README. Try a wrong key too.
2. Do the task as a user would, then make mistakes: empty fields, wrong numbers, the wrong file.
3. Check that a role without the right is refused, also when it sends the request without a button.
4. Look at the page at 390 pixels wide, and read the console for errors.
5. Report what was tested, what failed, and what was not tested.
