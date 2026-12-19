import sqlalchemy as sa
from alembic import op

revision = "003"
down_revision = "002"


def upgrade():
    for name in ("paused", "recover"):
        op.add_column(
            "jobs",
            sa.Column(name, sa.Boolean(), nullable=False, server_default=sa.false()),
        )
    for name in ("priority", "units", "total"):
        op.add_column(
            "jobs", sa.Column(name, sa.Integer(), nullable=False, server_default="0")
        )
    op.add_column("jobs", sa.Column("recovery", sa.String()))


def downgrade():
    for name in ("recovery", "total", "units", "priority", "recover", "paused"):
        op.drop_column("jobs", name)
