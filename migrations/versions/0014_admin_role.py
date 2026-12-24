"""the admin role"""

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

NAME = op.f("ck_users_role_valid")


def upgrade() -> None:
    op.drop_constraint(NAME, "users", type_="check")
    op.create_check_constraint(NAME, "users", "role IN ('admin','adjuster','viewer')")


def downgrade() -> None:
    op.drop_constraint(NAME, "users", type_="check")
    op.execute("UPDATE users SET role = 'viewer' WHERE role = 'admin'")
    op.create_check_constraint(NAME, "users", "role IN ('adjuster','viewer')")
