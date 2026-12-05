"""feedback_links.user_id FK to users

Revision ID: 000000000027
Revises: 000000000026
Create Date: 2026-12-05
"""
from typing import Sequence, Union

from alembic import op

revision: str = "000000000027"
down_revision: Union[str, None] = "000000000026"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_foreign_key(
        "fk_feedback_links_user_id",
        "feedback_links",
        "users",
        ["user_id"],
        ["user_id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint("fk_feedback_links_user_id", "feedback_links", type_="foreignkey")
