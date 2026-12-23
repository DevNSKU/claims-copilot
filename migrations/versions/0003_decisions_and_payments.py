"""decisions and payments"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("username", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("role IN ('adjuster','viewer')", name=op.f("ck_users_role_valid")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("username", name=op.f("uq_users_username")),
    )
    op.create_table(
        "decisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("claim_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "split", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True
        ),
        sa.Column("decided_by", sa.Uuid(), nullable=False),
        sa.Column(
            "decided_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(action = 'approve') = (split IS NOT NULL)",
            name=op.f("ck_decisions_split_only_on_approve"),
        ),
        sa.CheckConstraint(
            "action = 'approve' OR (reason IS NOT NULL AND btrim(reason) <> '')",
            name=op.f("ck_decisions_reason_required"),
        ),
        sa.CheckConstraint(
            "action IN ('approve','reject','request_info')", name=op.f("ck_decisions_action_valid")
        ),
        sa.ForeignKeyConstraint(
            ["claim_id"], ["claims.id"], name=op.f("fk_decisions_claim_id_claims")
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"], ["users.id"], name=op.f("fk_decisions_decided_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_decisions")),
        sa.UniqueConstraint("id", "action", name=op.f("uq_decisions_id_action")),
    )
    op.create_index("ix_decisions_claim_id", "decisions", ["claim_id"], unique=False)
    op.create_index(
        "one_final_decision",
        "decisions",
        ["claim_id"],
        unique=True,
        postgresql_where=sa.text("action IN ('approve','reject')"),
    )
    op.create_table(
        "payments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("decision_id", sa.Uuid(), nullable=False),
        sa.Column("decision_action", sa.Text(), nullable=False),
        sa.Column("payee_id", sa.Uuid(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("currency", sa.CHAR(length=3), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("decision_action = 'approve'", name=op.f("ck_payments_approved_only")),
        sa.CheckConstraint("status IN ('created')", name=op.f("ck_payments_status_valid")),
        sa.CheckConstraint("amount > 0", name=op.f("ck_payments_amount_positive")),
        sa.ForeignKeyConstraint(
            ["decision_id", "decision_action"],
            ["decisions.id", "decisions.action"],
            name=op.f("fk_payments_decision_id_decisions"),
        ),
        sa.ForeignKeyConstraint(
            ["payee_id"], ["payees.id"], name=op.f("fk_payments_payee_id_payees")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payments")),
        sa.UniqueConstraint(
            "decision_id", "payee_id", name=op.f("uq_payments_decision_id_payee_id")
        ),
    )
    op.add_column("audit_events", sa.Column("actor_user_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_audit_events_actor_user_id_users"),
        "audit_events",
        "users",
        ["actor_user_id"],
        ["id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_audit_events_actor_user_id_users"), "audit_events", type_="foreignkey"
    )
    op.drop_column("audit_events", "actor_user_id")
    op.drop_table("payments")
    op.drop_index(
        "one_final_decision",
        table_name="decisions",
        postgresql_where=sa.text("action IN ('approve','reject')"),
    )
    op.drop_index("ix_decisions_claim_id", table_name="decisions")
    op.drop_table("decisions")
    op.drop_table("users")
