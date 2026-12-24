"""policy clauses with full-text search"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "policy_clauses",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("form_id", sa.Uuid(), nullable=False),
        sa.Column("section_id", sa.Text(), nullable=False),
        sa.Column("heading", sa.Text(), nullable=False),
        sa.Column("heading_path", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column(
            "search_text",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('english', heading || ' ' || text)", persisted=True),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('coverage','exclusion','condition','definition','deductible','limit')",
            name=op.f("ck_policy_clauses_kind_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["form_id"], ["policy_forms.id"], name=op.f("fk_policy_clauses_form_id_policy_forms")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_policy_clauses")),
        sa.UniqueConstraint(
            "form_id", "section_id", name=op.f("uq_policy_clauses_form_id_section_id")
        ),
    )
    op.create_index(
        "ix_policy_clauses_search_text",
        "policy_clauses",
        ["search_text"],
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_table("policy_clauses")
