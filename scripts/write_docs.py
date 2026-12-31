"""Write docs/schema.sql and docs/openapi.yaml from the code: make docs"""

from pathlib import Path

import yaml
from sqlalchemy import create_engine
from sqlalchemy.schema import CreateIndex, CreateTable

from claims_copilot.db.tables import Base
from claims_copilot.main import app

DOCS = Path(__file__).parents[1] / "docs"
SCHEMA = DOCS / "schema.sql"
OPENAPI = DOCS / "openapi.yaml"

PURPOSE = {
    "users": "People who can sign in: admin, adjuster or viewer.",
    "api_keys": "Sign-in keys. Only the hash is stored, never the key.",
    "policy_forms": "A policy wording, such as HO-DEMO.",
    "policies": "A customer's policy: who, how much and for which dates.",
    "policy_clauses": "The wording, one clause per row, ready for search by word and by meaning.",
    "claims": "One claim. The details stay empty until the letter is read.",
    "payees": "Who should be paid for a claim, and which share.",
    "claim_documents": "The letter exactly as it came in, with its text.",
    "assessments": "One run of the assistant. A claim has at most one active run.",
    "proposals": "What the assistant suggested. A new run adds a new version.",
    "llm_calls": "Every question to an AI, with its answer, tokens, cost and time.",
    "decisions": "What a person decided. A claim is approved or rejected only once.",
    "payments": "One record per payee. It can only point to an approval.",
    "idempotency_keys": "Requests already done, so that sending one twice pays once.",
    "audit_events": "The history. Rows can be added but never changed or deleted.",
}

BEFORE = """\
-- The database of Claims Copilot (PostgreSQL 17 with pgvector).
-- Made by scripts/write_docs.py from src/claims_copilot/db/tables.py. Do not edit it by hand.
-- The app creates its tables with the migrations in migrations/versions, not with this file.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE SEQUENCE claim_number_seq START WITH 1001;
"""

AFTER = """\
ALTER SEQUENCE claim_number_seq OWNED BY claims.claim_number;

CREATE FUNCTION refuse_history_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit_events can only be added to';
END
$$;

CREATE TRIGGER audit_events_append_only BEFORE UPDATE OR DELETE ON audit_events
FOR EACH ROW EXECUTE FUNCTION refuse_history_change();
"""


def schema() -> str:
    dialect = create_engine("postgresql+psycopg://").dialect
    parts = [BEFORE]
    for table in Base.metadata.sorted_tables:
        ddl = str(CreateTable(table).compile(dialect=dialect)).strip().replace("\t", "    ")
        lines = [line.rstrip() for line in ddl.splitlines()]
        parts.append("\n".join([f"-- {PURPOSE[table.name]}", *lines]) + ";\n")
        for index in sorted(table.indexes, key=lambda index: str(index.name)):
            parts.append(f"{CreateIndex(index).compile(dialect=dialect)};\n")
    return "\n".join([*parts, AFTER])


def openapi() -> str:
    spec = yaml.safe_dump(app.openapi(), sort_keys=False, allow_unicode=True, width=100)
    return f"# Made by scripts/write_docs.py from the code. Do not edit it by hand.\n{spec}"


if __name__ == "__main__":
    for path, content in [(SCHEMA, schema()), (OPENAPI, openapi())]:
        path.write_text(content, encoding="utf-8")
        print(f"Wrote {path}")
