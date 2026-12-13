import sqlalchemy as sa
from alembic import op

revision = "002"
down_revision = "001"


def upgrade():
    op.add_column("jobs", sa.Column("reuse_key", sa.String))
    op.create_index("ix_jobs_reuse_key", "jobs", ["reuse_key"])


def downgrade():
    op.drop_index("ix_jobs_reuse_key", table_name="jobs")
    op.drop_column("jobs", "reuse_key")
