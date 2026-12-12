import sqlalchemy as sa
from alembic import op

revision = "001"
down_revision = None


def upgrade():
    op.create_table(
        "jobs",
        sa.Column("id", sa.String, primary_key=True),
        *(
            sa.Column(k, sa.String, nullable=False)
            for k in ("video_id", "parent", "token", "status")
        ),
        sa.Column("video_title", sa.String),
        *(sa.Column(k, sa.JSON) for k in ("warnings", "result", "error", "payload")),
        *(sa.Column(k, sa.Integer) for k in ("generation", "attempts")),
        *(
            sa.Column(k, sa.Float)
            for k in ("duration_sec", "created", "due", "retry_at", "finished")
        ),
    )
    op.create_index("ix_jobs_due", "jobs", ["due"])


def downgrade():
    op.drop_table("jobs")
