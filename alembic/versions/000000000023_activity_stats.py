"""users.button_clicks + users.start_count columns

Revision ID: 000000000023
Revises: 000000000022
Create Date: 2026-12-09
"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "000000000023"
down_revision: Union[str, None] = "000000000022"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "button_clicks", sa.Integer(), server_default="0", nullable=False
        ),
    )
    op.add_column(
        "users",
        sa.Column(
            "start_count", sa.Integer(), server_default="0", nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "start_count")
    op.drop_column("users", "button_clicks")
