"""the meaning of each policy clause, as a vector"""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import VECTOR

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.add_column("policy_clauses", sa.Column("embedding", VECTOR(384), nullable=True))


def downgrade() -> None:
    op.drop_column("policy_clauses", "embedding")
