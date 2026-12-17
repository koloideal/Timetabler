"""anomaly review revision state

Revision ID: 000000000030
Revises: 000000000029
Create Date: 2026-12-17
"""
from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import TIMESTAMP

from alembic import op

revision: str = "000000000030"
down_revision: Union[str, None] = "000000000029"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "timetable_revisions",
        sa.Column("anomaly_reported_at", TIMESTAMP(timezone=True), nullable=True),
    )
    op.drop_constraint(
        "ck_timetable_revisions_status", "timetable_revisions", type_="check"
    )
    op.create_check_constraint(
        "ck_timetable_revisions_status",
        "timetable_revisions",
        "status IN ('settling', 'anomaly_review', 'pending_approval', 'approved', 'published', 'hidden', 'rejected')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_timetable_revisions_status", "timetable_revisions", type_="check"
    )
    op.create_check_constraint(
        "ck_timetable_revisions_status",
        "timetable_revisions",
        "status IN ('settling', 'pending_approval', 'approved', 'published', 'hidden', 'rejected')",
    )
    op.drop_column("timetable_revisions", "anomaly_reported_at")
