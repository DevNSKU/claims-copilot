"""assessments, proposals and AI calls"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

JSON = postgresql.JSONB(astext_type=sa.Text())
OPTIONAL_JSON = postgresql.JSONB(none_as_null=True, astext_type=sa.Text())
MONEY = sa.Numeric(precision=12, scale=2)
TIME = sa.DateTime(timezone=True)


def created_at() -> sa.Column[sa.DateTime]:
    return sa.Column("created_at", TIME, server_default=sa.text("now()"), nullable=False)


def upgrade() -> None:
    op.create_table(
        "assessments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("claim_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("step", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        created_at(),
        sa.Column("started_at", TIME, nullable=True),
        sa.Column("finished_at", TIME, nullable=True),
        sa.CheckConstraint(
            "status IN ('queued','running','succeeded','failed')",
            name=op.f("ck_assessments_status_valid"),
        ),
        sa.CheckConstraint(
            "step IN ('reading','checking_policy','proposing')",
            name=op.f("ck_assessments_step_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["claim_id"], ["claims.id"], name=op.f("fk_assessments_claim_id_claims")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assessments")),
    )
    op.create_index("ix_assessments_claim_id", "assessments", ["claim_id"])
    op.create_index(
        "one_active_assessment",
        "assessments",
        ["claim_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued','running')"),
    )
    op.create_table(
        "proposals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("claim_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("covered_loss", MONEY, nullable=False),
        sa.Column("coverage_limit", MONEY, nullable=False),
        sa.Column("deductible", MONEY, nullable=False),
        sa.Column("payable", MONEY, nullable=False),
        sa.Column("currency", sa.CHAR(length=3), nullable=False),
        sa.Column("split", JSON, nullable=False),
        sa.Column("citations", JSON, nullable=False),
        sa.Column("warnings", JSON, nullable=False),
        sa.Column("model", sa.Text(), nullable=True),
        created_at(),
        sa.CheckConstraint(
            "outcome IN ('APPROVE','REJECT','NEEDS_INFO')", name=op.f("ck_proposals_outcome_valid")
        ),
        sa.CheckConstraint(
            "payable >= 0 AND payable <= coverage_limit AND payable <= covered_loss",
            name=op.f("ck_proposals_payable_range"),
        ),
        sa.ForeignKeyConstraint(
            ["claim_id"], ["claims.id"], name=op.f("fk_proposals_claim_id_claims")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_proposals")),
        sa.UniqueConstraint("claim_id", "version", name=op.f("uq_proposals_claim_id_version")),
    )
    op.create_table(
        "llm_calls",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("claim_id", sa.Uuid(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("cost_usd", sa.Numeric(precision=10, scale=6), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("answer", OPTIONAL_JSON, nullable=True),
        created_at(),
        sa.CheckConstraint("status IN ('ok','error')", name=op.f("ck_llm_calls_status_valid")),
        sa.ForeignKeyConstraint(
            ["claim_id"], ["claims.id"], name=op.f("fk_llm_calls_claim_id_claims")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_llm_calls")),
    )
    op.create_index("ix_llm_calls_claim_id", "llm_calls", ["claim_id"])
    op.add_column("decisions", sa.Column("proposal_id", sa.Uuid(), nullable=True))
    op.add_column(
        "decisions",
        sa.Column("split_changed", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.create_foreign_key(
        op.f("fk_decisions_proposal_id_proposals"),
        "decisions",
        "proposals",
        ["proposal_id"],
        ["id"],
    )


def downgrade() -> None:
    op.drop_constraint(op.f("fk_decisions_proposal_id_proposals"), "decisions", type_="foreignkey")
    op.drop_column("decisions", "split_changed")
    op.drop_column("decisions", "proposal_id")
    op.drop_table("llm_calls")
    op.drop_table("proposals")
    op.drop_table("assessments")
