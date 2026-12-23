"""what the AI read from the document, and payees whose role and share are not decided yet"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "claims", sa.Column("extraction", postgresql.JSONB(none_as_null=True), nullable=True)
    )
    op.alter_column("payees", "role", nullable=True)
    op.alter_column("payees", "share_percent", nullable=True)


def downgrade() -> None:
    op.alter_column("payees", "share_percent", nullable=False)
    op.alter_column("payees", "role", nullable=False)
    op.drop_column("claims", "extraction")
