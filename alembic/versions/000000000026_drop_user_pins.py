"""drop dead users.pin_enabled/pinned_message_ids columns

Revision ID: 000000000026
Revises: 000000000025
Create Date: 2026-12-05
"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "000000000026"
down_revision: Union[str, None] = "000000000025"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_column("users", "pin_enabled")
    op.drop_column("users", "pinned_message_ids")


def downgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "pinned_message_ids",
            sa.ARRAY(sa.BigInteger()),
            server_default="{}",
            nullable=False,
        ),
    )
    op.add_column(
        "users",
        sa.Column(
            "pin_enabled", sa.Boolean(), server_default="false", nullable=False
        ),
    )
