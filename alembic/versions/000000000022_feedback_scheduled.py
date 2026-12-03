"""feedback_links + scheduled_broadcasts tables

Revision ID: 000000000022
Revises: 000000000021
Create Date: 2026-12-09
"""
from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY, TIMESTAMP

from alembic import op

revision: str = "000000000022"
down_revision: Union[str, None] = "000000000021"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "feedback_links",
        sa.Column("copy_message_id", sa.BigInteger(), primary_key=True),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("original_message_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            TIMESTAMP(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_table(
        "scheduled_broadcasts",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("label", sa.String(), nullable=False),
        sa.Column("src_chat_id", sa.BigInteger(), nullable=False),
        sa.Column("src_message_id", sa.Integer(), nullable=False),
        sa.Column("run_at", TIMESTAMP(timezone=True), nullable=False),
        sa.Column(
            "user_ids", ARRAY(sa.BigInteger()), server_default="{}", nullable=False
        ),
        sa.Column(
            "chat_ids", ARRAY(sa.BigInteger()), server_default="{}", nullable=False
        ),
        sa.Column(
            "created_at",
            TIMESTAMP(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_table("scheduled_broadcasts")
    op.drop_table("feedback_links")
