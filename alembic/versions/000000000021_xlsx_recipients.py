"""xlsx_recipient flag on users — auto xlsx on schedule publish

Revision ID: 000000000021
Revises: 000000000020
Create Date: 2026-12-08
"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "000000000021"
down_revision: Union[str, None] = "000000000020"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "xlsx_recipient",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "xlsx_recipient")
