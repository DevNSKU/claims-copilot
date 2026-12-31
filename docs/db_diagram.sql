-- The database of Claims Copilot (PostgreSQL 17 with pgvector).
-- Made by scripts/write_schema.py from src/claims_copilot/db/tables.py. Do not edit it by hand.
-- The app creates its tables with the migrations in migrations/versions, not with this file.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE SEQUENCE claim_number_seq START WITH 1001;

-- One claim. The details stay empty until the letter is read.
CREATE TABLE claims (
    id UUID NOT NULL,
    claim_number TEXT DEFAULT 'CLM-' || nextval('claim_number_seq') NOT NULL,
    status TEXT NOT NULL,
    version INTEGER DEFAULT 1 NOT NULL,
    policy_number TEXT,
    claimant_name TEXT,
    loss_date DATE,
    reported_amount NUMERIC(12, 2),
    currency CHAR(3) DEFAULT 'USD' NOT NULL,
    description TEXT,
    extraction JSONB,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_claims PRIMARY KEY (id),
    CONSTRAINT ck_claims_status_valid CHECK (status IN ('RECEIVED','EXTRACTED','NEEDS_INFO','PROPOSED','PAID','REJECTED')),
    CONSTRAINT ck_claims_reported_amount_positive CHECK (reported_amount > 0),
    CONSTRAINT ck_claims_version_positive CHECK (version >= 1),
    CONSTRAINT ck_claims_currency_valid CHECK (currency IN ('USD')),
    CONSTRAINT uq_claims_claim_number UNIQUE (claim_number),
    CONSTRAINT ck_claims_details_known CHECK (status IN ('RECEIVED','NEEDS_INFO') OR num_nulls(policy_number, claimant_name, loss_date, reported_amount, description) = 0)
);

CREATE INDEX ix_claims_created_at_id ON claims (created_at, id);

-- A policy wording, such as HO-DEMO.
CREATE TABLE policy_forms (
    id UUID NOT NULL,
    code TEXT NOT NULL,
    title TEXT NOT NULL,
    source_url TEXT,
    licence TEXT NOT NULL,
    CONSTRAINT pk_policy_forms PRIMARY KEY (id),
    CONSTRAINT uq_policy_forms_code UNIQUE (code)
);

-- People who can sign in: admin, adjuster or viewer.
CREATE TABLE users (
    id UUID NOT NULL,
    username TEXT NOT NULL,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    disabled_at TIMESTAMP WITH TIME ZONE,
    CONSTRAINT pk_users PRIMARY KEY (id),
    CONSTRAINT uq_users_username UNIQUE (username),
    CONSTRAINT ck_users_role_valid CHECK (role IN ('admin','adjuster','viewer'))
);

-- Sign-in keys. Only the hash is stored, never the key.
CREATE TABLE api_keys (
    id UUID NOT NULL,
    user_id UUID NOT NULL,
    key_hash CHAR(64) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    revoked_at TIMESTAMP WITH TIME ZONE,
    CONSTRAINT pk_api_keys PRIMARY KEY (id),
    CONSTRAINT uq_api_keys_key_hash UNIQUE (key_hash),
    CONSTRAINT fk_api_keys_user_id_users FOREIGN KEY(user_id) REFERENCES users (id)
);

-- One run of the assistant. A claim has at most one active run.
CREATE TABLE assessments (
    id UUID NOT NULL,
    claim_id UUID NOT NULL,
    status TEXT NOT NULL,
    step TEXT,
    error TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    started_at TIMESTAMP WITH TIME ZONE,
    finished_at TIMESTAMP WITH TIME ZONE,
    CONSTRAINT pk_assessments PRIMARY KEY (id),
    CONSTRAINT ck_assessments_status_valid CHECK (status IN ('queued','running','succeeded','failed')),
    CONSTRAINT ck_assessments_step_valid CHECK (step IN ('reading','checking_policy','proposing')),
    CONSTRAINT fk_assessments_claim_id_claims FOREIGN KEY(claim_id) REFERENCES claims (id)
);

CREATE INDEX ix_assessments_claim_id ON assessments (claim_id);

CREATE UNIQUE INDEX one_active_assessment ON assessments (claim_id) WHERE status IN ('queued','running');

-- The history. Rows can be added but never changed or deleted.
CREATE TABLE audit_events (
    id BIGINT GENERATED ALWAYS AS IDENTITY,
    claim_id UUID,
    actor_kind TEXT NOT NULL,
    actor_user_id UUID,
    action TEXT NOT NULL,
    before JSONB,
    after JSONB,
    at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_audit_events PRIMARY KEY (id),
    CONSTRAINT ck_audit_events_actor_kind_valid CHECK (actor_kind IN ('user','system','ai')),
    CONSTRAINT fk_audit_events_claim_id_claims FOREIGN KEY(claim_id) REFERENCES claims (id),
    CONSTRAINT fk_audit_events_actor_user_id_users FOREIGN KEY(actor_user_id) REFERENCES users (id)
);

CREATE INDEX ix_audit_events_claim_id_id ON audit_events (claim_id, id);

-- The letter exactly as it came in, with its text.
CREATE TABLE claim_documents (
    id UUID NOT NULL,
    claim_id UUID NOT NULL,
    kind TEXT NOT NULL,
    filename TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    sha256 CHAR(64) NOT NULL,
    content BYTEA NOT NULL,
    plain_text TEXT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_claim_documents PRIMARY KEY (id),
    CONSTRAINT ck_claim_documents_kind_valid CHECK (kind IN ('pdf','text')),
    CONSTRAINT ck_claim_documents_size_range CHECK (size_bytes BETWEEN 1 AND 5242880),
    CONSTRAINT fk_claim_documents_claim_id_claims FOREIGN KEY(claim_id) REFERENCES claims (id)
);

CREATE INDEX ix_claim_documents_claim_id ON claim_documents (claim_id);

CREATE INDEX ix_claim_documents_sha256 ON claim_documents (sha256);

-- Requests already done, so that sending one twice pays once.
CREATE TABLE idempotency_keys (
    key TEXT NOT NULL,
    user_id UUID,
    request_hash CHAR(64) NOT NULL,
    response_body JSONB NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_idempotency_keys PRIMARY KEY (key),
    CONSTRAINT ck_idempotency_keys_key_length CHECK (length(key) BETWEEN 1 AND 200),
    CONSTRAINT fk_idempotency_keys_user_id_users FOREIGN KEY(user_id) REFERENCES users (id)
);

-- Every question to an AI, with its answer, tokens, cost and time.
CREATE TABLE llm_calls (
    id UUID NOT NULL,
    claim_id UUID NOT NULL,
    purpose TEXT NOT NULL,
    model TEXT,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    cost_usd NUMERIC(10, 6),
    latency_ms INTEGER NOT NULL,
    status TEXT NOT NULL,
    prompt TEXT NOT NULL,
    answer JSONB,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_llm_calls PRIMARY KEY (id),
    CONSTRAINT ck_llm_calls_status_valid CHECK (status IN ('ok','error')),
    CONSTRAINT fk_llm_calls_claim_id_claims FOREIGN KEY(claim_id) REFERENCES claims (id)
);

CREATE INDEX ix_llm_calls_claim_id ON llm_calls (claim_id);

-- Who should be paid for a claim, and which share.
CREATE TABLE payees (
    id UUID NOT NULL,
    claim_id UUID NOT NULL,
    position INTEGER NOT NULL,
    name TEXT NOT NULL,
    role TEXT,
    share_percent NUMERIC(5, 2),
    CONSTRAINT pk_payees PRIMARY KEY (id),
    CONSTRAINT uq_payees_claim_id_position UNIQUE (claim_id, position),
    CONSTRAINT ck_payees_role_valid CHECK (role IN ('insured','mortgagee','contractor','other')),
    CONSTRAINT ck_payees_share_percent_range CHECK (share_percent > 0 AND share_percent <= 100),
    CONSTRAINT fk_payees_claim_id_claims FOREIGN KEY(claim_id) REFERENCES claims (id)
);

-- A customer's policy: who, how much and for which dates.
CREATE TABLE policies (
    id UUID NOT NULL,
    policy_number TEXT NOT NULL,
    form_id UUID NOT NULL,
    insured_name TEXT NOT NULL,
    mortgagee_name TEXT,
    coverage_limit NUMERIC(12, 2) NOT NULL,
    deductible NUMERIC(12, 2) NOT NULL,
    currency CHAR(3) NOT NULL,
    start_date DATE NOT NULL,
    end_date DATE NOT NULL,
    CONSTRAINT pk_policies PRIMARY KEY (id),
    CONSTRAINT uq_policies_policy_number UNIQUE (policy_number),
    CONSTRAINT ck_policies_coverage_limit_positive CHECK (coverage_limit > 0),
    CONSTRAINT ck_policies_deductible_not_negative CHECK (deductible >= 0),
    CONSTRAINT ck_policies_currency_valid CHECK (currency IN ('USD')),
    CONSTRAINT ck_policies_ends_after_start CHECK (end_date > start_date),
    CONSTRAINT fk_policies_form_id_policy_forms FOREIGN KEY(form_id) REFERENCES policy_forms (id)
);

-- The wording, one clause per row, ready for search by word and by meaning.
CREATE TABLE policy_clauses (
    id UUID NOT NULL,
    form_id UUID NOT NULL,
    section_id TEXT NOT NULL,
    heading TEXT NOT NULL,
    heading_path TEXT NOT NULL,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    ordinal INTEGER NOT NULL,
    search_text TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', heading || ' ' || text)) STORED NOT NULL,
    embedding VECTOR(384),
    CONSTRAINT pk_policy_clauses PRIMARY KEY (id),
    CONSTRAINT uq_policy_clauses_form_id_section_id UNIQUE (form_id, section_id),
    CONSTRAINT ck_policy_clauses_kind_valid CHECK (kind IN ('coverage','exclusion','condition','definition','deductible','limit')),
    CONSTRAINT fk_policy_clauses_form_id_policy_forms FOREIGN KEY(form_id) REFERENCES policy_forms (id)
);

CREATE INDEX ix_policy_clauses_search_text ON policy_clauses USING gin (search_text);

-- What the assistant suggested. A new run adds a new version.
CREATE TABLE proposals (
    id UUID NOT NULL,
    claim_id UUID NOT NULL,
    version INTEGER NOT NULL,
    outcome TEXT NOT NULL,
    reason TEXT NOT NULL,
    covered_loss NUMERIC(12, 2) NOT NULL,
    coverage_limit NUMERIC(12, 2) NOT NULL,
    deductible NUMERIC(12, 2) NOT NULL,
    payable NUMERIC(12, 2) NOT NULL,
    currency CHAR(3) NOT NULL,
    split JSONB NOT NULL,
    citations JSONB NOT NULL,
    warnings JSONB NOT NULL,
    model TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_proposals PRIMARY KEY (id),
    CONSTRAINT uq_proposals_claim_id_version UNIQUE (claim_id, version),
    CONSTRAINT ck_proposals_outcome_valid CHECK (outcome IN ('APPROVE','REJECT','NEEDS_INFO')),
    CONSTRAINT ck_proposals_payable_range CHECK (payable >= 0 AND payable <= coverage_limit AND payable <= covered_loss),
    CONSTRAINT fk_proposals_claim_id_claims FOREIGN KEY(claim_id) REFERENCES claims (id)
);

-- What a person decided. A claim is approved or rejected only once.
CREATE TABLE decisions (
    id UUID NOT NULL,
    claim_id UUID NOT NULL,
    action TEXT NOT NULL,
    reason TEXT,
    split JSONB,
    proposal_id UUID,
    split_changed BOOLEAN DEFAULT false NOT NULL,
    decided_by UUID NOT NULL,
    decided_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_decisions PRIMARY KEY (id),
    CONSTRAINT uq_decisions_id_action UNIQUE (id, action),
    CONSTRAINT ck_decisions_action_valid CHECK (action IN ('approve','reject','request_info')),
    CONSTRAINT ck_decisions_reason_required CHECK (action = 'approve' OR (reason IS NOT NULL AND btrim(reason) <> '')),
    CONSTRAINT ck_decisions_split_only_on_approve CHECK ((action = 'approve') = (split IS NOT NULL)),
    CONSTRAINT fk_decisions_claim_id_claims FOREIGN KEY(claim_id) REFERENCES claims (id),
    CONSTRAINT fk_decisions_proposal_id_proposals FOREIGN KEY(proposal_id) REFERENCES proposals (id),
    CONSTRAINT fk_decisions_decided_by_users FOREIGN KEY(decided_by) REFERENCES users (id)
);

CREATE INDEX ix_decisions_claim_id ON decisions (claim_id);

CREATE UNIQUE INDEX one_final_decision ON decisions (claim_id) WHERE action IN ('approve','reject');

-- One record per payee. It can only point to an approval.
CREATE TABLE payments (
    id UUID NOT NULL,
    decision_id UUID NOT NULL,
    decision_action TEXT NOT NULL,
    payee_id UUID NOT NULL,
    amount NUMERIC(12, 2) NOT NULL,
    currency CHAR(3) NOT NULL,
    status TEXT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_payments PRIMARY KEY (id),
    CONSTRAINT fk_payments_decision_id_decisions FOREIGN KEY(decision_id, decision_action) REFERENCES decisions (id, action),
    CONSTRAINT uq_payments_decision_id_payee_id UNIQUE (decision_id, payee_id),
    CONSTRAINT ck_payments_approved_only CHECK (decision_action = 'approve'),
    CONSTRAINT ck_payments_amount_positive CHECK (amount > 0),
    CONSTRAINT ck_payments_status_valid CHECK (status IN ('created')),
    CONSTRAINT fk_payments_payee_id_payees FOREIGN KEY(payee_id) REFERENCES payees (id)
);

ALTER SEQUENCE claim_number_seq OWNED BY claims.claim_number;

CREATE FUNCTION refuse_history_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit_events can only be added to';
END
$$;

CREATE TRIGGER audit_events_append_only BEFORE UPDATE OR DELETE ON audit_events
FOR EACH ROW EXECUTE FUNCTION refuse_history_change();
