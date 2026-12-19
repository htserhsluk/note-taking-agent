"""Measure time spent inside workers, excluding pauses and queue delays."""

import sqlalchemy as sa
from alembic import op

revision = "004"
down_revision = "003"


def upgrade():
    op.create_index("ix_jobs_finished", "jobs", ["finished"])
    for name in ("activity", "active_since"):
        op.add_column("jobs", sa.Column(name, sa.Float()))
    op.add_column(
        "jobs", sa.Column("elapsed", sa.Float(), nullable=False, server_default="0")
    )


def downgrade():
    op.drop_index("ix_jobs_finished", table_name="jobs")
    for name in ("activity", "active_since", "elapsed"):
        op.drop_column("jobs", name)
