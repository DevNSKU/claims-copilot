"""idempotency keys for requests made without a login, such as a new claim"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("idempotency_keys", "user_id", existing_type=sa.Uuid(), nullable=True)


def downgrade() -> None:
    op.execute("DELETE FROM idempotency_keys WHERE user_id IS NULL")
    op.alter_column("idempotency_keys", "user_id", existing_type=sa.Uuid(), nullable=False)
