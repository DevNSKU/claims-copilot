"""claims and payees"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "claims",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("policy_number", sa.Text(), nullable=False),
        sa.Column("claimant_name", sa.Text(), nullable=False),
        sa.Column("loss_date", sa.Date(), nullable=False),
        sa.Column("reported_amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('RECEIVED','EXTRACTED','NEEDS_INFO','PROPOSED','PAID','REJECTED')",
            name=op.f("ck_claims_status_valid"),
        ),
        sa.CheckConstraint("reported_amount > 0", name=op.f("ck_claims_reported_amount_positive")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_claims")),
    )
    op.create_index("ix_claims_created_at_id", "claims", ["created_at", "id"], unique=False)
    op.create_table(
        "payees",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("claim_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("share_percent", sa.Numeric(precision=5, scale=2), nullable=False),
        sa.CheckConstraint(
            "role IN ('insured','mortgagee','contractor','other')",
            name=op.f("ck_payees_role_valid"),
        ),
        sa.CheckConstraint(
            "share_percent > 0 AND share_percent <= 100", name=op.f("ck_payees_share_percent_range")
        ),
        sa.ForeignKeyConstraint(
            ["claim_id"], ["claims.id"], name=op.f("fk_payees_claim_id_claims")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payees")),
        sa.UniqueConstraint("claim_id", "position", name=op.f("uq_payees_claim_id_position")),
    )


def downgrade() -> None:
    op.drop_table("payees")
    op.drop_index("ix_claims_created_at_id", table_name="claims")
    op.drop_table("claims")
