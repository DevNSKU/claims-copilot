"""claim documents, and claims whose details are not known yet"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

DETAILS = ["policy_number", "claimant_name", "loss_date", "reported_amount", "description"]


def upgrade() -> None:
    for column in DETAILS:
        op.alter_column("claims", column, nullable=True)
    op.create_check_constraint(
        op.f("ck_claims_details_known"),
        "claims",
        "status IN ('RECEIVED','NEEDS_INFO') OR num_nulls(policy_number, claimant_name, "
        "loss_date, reported_amount, description) = 0",
    )
    op.create_table(
        "claim_documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("claim_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.CHAR(length=64), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("plain_text", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("kind IN ('pdf','text')", name=op.f("ck_claim_documents_kind_valid")),
        sa.CheckConstraint(
            "size_bytes BETWEEN 1 AND 5242880", name=op.f("ck_claim_documents_size_range")
        ),
        sa.ForeignKeyConstraint(
            ["claim_id"], ["claims.id"], name=op.f("fk_claim_documents_claim_id_claims")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_claim_documents")),
    )
    op.create_index("ix_claim_documents_claim_id", "claim_documents", ["claim_id"])
    op.create_index("ix_claim_documents_sha256", "claim_documents", ["sha256"])


def downgrade() -> None:
    op.drop_table("claim_documents")
    op.drop_constraint(op.f("ck_claims_details_known"), "claims", type_="check")
    for column in DETAILS:
        op.alter_column("claims", column, nullable=False)
