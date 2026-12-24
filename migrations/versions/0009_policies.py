"""policy forms and policies"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "policy_forms",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("licence", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_policy_forms")),
        sa.UniqueConstraint("code", name=op.f("uq_policy_forms_code")),
    )
    op.create_table(
        "policies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("policy_number", sa.Text(), nullable=False),
        sa.Column("form_id", sa.Uuid(), nullable=False),
        sa.Column("insured_name", sa.Text(), nullable=False),
        sa.Column("mortgagee_name", sa.Text(), nullable=True),
        sa.Column("coverage_limit", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("deductible", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("currency", sa.CHAR(length=3), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.CheckConstraint("coverage_limit > 0", name=op.f("ck_policies_coverage_limit_positive")),
        sa.CheckConstraint("currency IN ('USD')", name=op.f("ck_policies_currency_valid")),
        sa.CheckConstraint("deductible >= 0", name=op.f("ck_policies_deductible_not_negative")),
        sa.CheckConstraint("end_date > start_date", name=op.f("ck_policies_ends_after_start")),
        sa.ForeignKeyConstraint(
            ["form_id"], ["policy_forms.id"], name=op.f("fk_policies_form_id_policy_forms")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_policies")),
        sa.UniqueConstraint("policy_number", name=op.f("uq_policies_policy_number")),
    )


def downgrade() -> None:
    op.drop_table("policies")
    op.drop_table("policy_forms")
