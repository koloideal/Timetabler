"""user teacher subscriptions

Revision ID: 000000000017
Revises: 000000000016
Create Date: 2026-11-27
"""
from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY

from alembic import op

revision: str = "000000000017"
down_revision: Union[str, None] = "000000000016"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "teachers", ARRAY(sa.String()), nullable=False, server_default="{}"
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "teachers")
