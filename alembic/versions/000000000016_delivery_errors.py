"""delivery errors + user bot_blocked

Revision ID: 000000000016
Revises: 000000000015
Create Date: 2026-11-27
"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "000000000016"
down_revision: Union[str, None] = "000000000015"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("deliveries", sa.Column("error", sa.String(), nullable=True))
    op.add_column(
        "users",
        sa.Column("bot_blocked", sa.Boolean(), nullable=False, server_default="false"),
    )


def downgrade() -> None:
    op.drop_column("users", "bot_blocked")
    op.drop_column("deliveries", "error")
