"""scheduled_broadcasts.src_message_id -> src_message_ids array

Revision ID: 000000000024
Revises: 000000000023
Create Date: 2026-12-09
"""
from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY

from alembic import op

revision: str = "000000000024"
down_revision: Union[str, None] = "000000000023"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "scheduled_broadcasts",
        "src_message_id",
        new_column_name="src_message_ids",
        type_=ARRAY(sa.Integer()),
        postgresql_using="ARRAY[src_message_id]",
        server_default="{}",
        nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        "scheduled_broadcasts",
        "src_message_ids",
        new_column_name="src_message_id",
        type_=sa.Integer(),
        postgresql_using="src_message_ids[1]",
        nullable=False,
    )
