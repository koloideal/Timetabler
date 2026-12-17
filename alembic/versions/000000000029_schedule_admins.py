"""schedule admins replace manual xlsx recipients

Revision ID: 000000000029
Revises: 000000000028
Create Date: 2026-12-17
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "000000000029"
down_revision: Union[str, None] = "000000000028"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "is_schedule_admin",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
    )
    op.execute("UPDATE users SET is_schedule_admin = xlsx_recipient")
    op.drop_column("users", "xlsx_recipient")


def downgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "xlsx_recipient",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
    )
    op.execute("UPDATE users SET xlsx_recipient = is_schedule_admin")
    op.drop_column("users", "is_schedule_admin")
