"""chat messages log for admin export

Revision ID: 000000000019
Revises: 000000000018
Create Date: 2026-11-28
"""
from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import TIMESTAMP

from alembic import op

revision: str = "000000000019"
down_revision: Union[str, None] = "000000000018"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "chat_messages",
        sa.Column("id", sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column("chat_id", sa.BigInteger(), nullable=False),
        sa.Column("message_id", sa.BigInteger(), nullable=False),
        sa.Column("sent_at", TIMESTAMP(timezone=True), nullable=False),
        sa.Column("from_user_id", sa.BigInteger(), nullable=True),
        sa.Column("from_name", sa.String(), nullable=True),
        sa.Column("from_username", sa.String(), nullable=True),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("file_id", sa.String(), nullable=True),
        sa.Column("file_name", sa.String(), nullable=True),
        sa.Column("file_size", sa.BigInteger(), nullable=True),
        sa.UniqueConstraint("chat_id", "message_id", name="uq_chat_messages_chat_msg"),
    )
    op.create_index(
        "ix_chat_messages_chat_sent", "chat_messages", ["chat_id", "sent_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_chat_messages_chat_sent", table_name="chat_messages")
    op.drop_table("chat_messages")
