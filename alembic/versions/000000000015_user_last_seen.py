"""user last seen

Revision ID: 000000000015
Revises: 000000000014
Create Date: 2026-11-27
"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "000000000015"
down_revision: Union[str, None] = "000000000014"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("last_seen_at", sa.TIMESTAMP(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "last_seen_at")
