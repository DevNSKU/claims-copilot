"""claim number, version, currency and updated_at"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("claims", sa.Column("claim_number", sa.Text(), nullable=True))
    op.add_column(
        "claims", sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False)
    )
    op.add_column(
        "claims",
        sa.Column("currency", sa.CHAR(length=3), server_default=sa.text("'USD'"), nullable=False),
    )
    op.add_column("claims", sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))

    op.execute("CREATE SEQUENCE claim_number_seq START WITH 1001 OWNED BY claims.claim_number")
    op.execute(
        """
        UPDATE claims
        SET claim_number = 'CLM-' || (1000 + numbered.position),
            updated_at = GREATEST(
                claims.created_at,
                (SELECT max(at) FROM audit_events WHERE audit_events.claim_id = claims.id)
            )
        FROM (
            SELECT id, row_number() OVER (ORDER BY created_at, id) AS position FROM claims
        ) AS numbered
        WHERE numbered.id = claims.id
        """
    )
    op.execute("SELECT setval('claim_number_seq', 1001 + count(*), false) FROM claims")

    op.alter_column(
        "claims",
        "claim_number",
        nullable=False,
        server_default=sa.text("'CLM-' || nextval('claim_number_seq')"),
    )
    op.alter_column("claims", "updated_at", nullable=False, server_default=sa.text("now()"))
    op.create_unique_constraint(op.f("uq_claims_claim_number"), "claims", ["claim_number"])
    op.create_check_constraint(op.f("ck_claims_version_positive"), "claims", "version >= 1")
    op.create_check_constraint(op.f("ck_claims_currency_valid"), "claims", "currency IN ('USD')")


def downgrade() -> None:
    op.drop_constraint(op.f("ck_claims_currency_valid"), "claims", type_="check")
    op.drop_constraint(op.f("ck_claims_version_positive"), "claims", type_="check")
    op.drop_constraint(op.f("uq_claims_claim_number"), "claims", type_="unique")
    op.drop_column("claims", "updated_at")
    op.drop_column("claims", "currency")
    op.drop_column("claims", "version")
    op.alter_column("claims", "claim_number", server_default=None)
    op.drop_column("claims", "claim_number")
