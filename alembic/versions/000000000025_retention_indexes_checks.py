"""retention indexes and enum integrity checks

Revision ID: 000000000025
Revises: 000000000024
Create Date: 2026-12-04
"""
from typing import Sequence, Union

from alembic import op

revision: str = "000000000025"
down_revision: Union[str, None] = "000000000024"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ix_chat_messages_sent_at", "chat_messages", ["sent_at"]
    )
    op.create_index(
        "ix_feedback_links_created_at", "feedback_links", ["created_at"]
    )
    op.create_index(
        "ix_deliveries_status_sent_at", "deliveries", ["status", "sent_at"]
    )

    op.create_check_constraint(
        "ck_channels_status",
        "channels",
        "status IN ('pending', 'approved', 'disabled')",
    )
    op.create_check_constraint(
        "ck_group_chats_status",
        "group_chats",
        "status IN ('active', 'not_configured', 'disabled')",
    )
    op.create_check_constraint(
        "ck_deliveries_kind",
        "deliveries",
        "kind IN ('channel', 'chat', 'dm')",
    )
    op.create_check_constraint(
        "ck_deliveries_status",
        "deliveries",
        "status IN ('pending', 'sent', 'failed')",
    )
    op.create_check_constraint(
        "ck_sent_messages_kind",
        "sent_messages",
        "kind IN ('channel', 'chat', 'dm')",
    )
    op.create_check_constraint(
        "ck_timetable_revisions_kind",
        "timetable_revisions",
        "kind IN ('new', 'edit')",
    )
    op.create_check_constraint(
        "ck_timetable_revisions_status",
        "timetable_revisions",
        "status IN ('settling', 'pending_approval', 'approved', 'published', 'hidden', 'rejected')",
    )
    op.create_check_constraint(
        "ck_timetable_revisions_weekday",
        "timetable_revisions",
        "weekday BETWEEN 0 AND 6",
    )
    op.create_check_constraint(
        "ck_sheet_sources_weekday",
        "sheet_sources",
        "weekday BETWEEN 0 AND 6",
    )


def downgrade() -> None:
    op.drop_constraint("ck_sheet_sources_weekday", "sheet_sources", type_="check")
    op.drop_constraint("ck_timetable_revisions_weekday", "timetable_revisions", type_="check")
    op.drop_constraint("ck_timetable_revisions_status", "timetable_revisions", type_="check")
    op.drop_constraint("ck_timetable_revisions_kind", "timetable_revisions", type_="check")
    op.drop_constraint("ck_sent_messages_kind", "sent_messages", type_="check")
    op.drop_constraint("ck_deliveries_status", "deliveries", type_="check")
    op.drop_constraint("ck_deliveries_kind", "deliveries", type_="check")
    op.drop_constraint("ck_group_chats_status", "group_chats", type_="check")
    op.drop_constraint("ck_channels_status", "channels", type_="check")

    op.drop_index("ix_deliveries_status_sent_at", table_name="deliveries")
    op.drop_index("ix_feedback_links_created_at", table_name="feedback_links")
    op.drop_index("ix_chat_messages_sent_at", table_name="chat_messages")
