"""Persist window checkpoints, progress and sync heartbeats."""

import sqlalchemy as sa
from alembic import op

revision = "321fd781930a"
down_revision = "2d1626a35cac"


def upgrade():
    op.add_column("garmin_sync_state", sa.Column("progress", sa.JSON()))
    op.add_column("garmin_sync_state", sa.Column("updated_at", sa.String()))


def downgrade():
    with op.batch_alter_table("garmin_sync_state") as batch:
        batch.drop_column("updated_at")
        batch.drop_column("progress")
