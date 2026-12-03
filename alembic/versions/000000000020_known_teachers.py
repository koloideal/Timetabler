"""persistent teacher directory seeded from revision entries

Revision ID: 000000000020
Revises: 000000000019
Create Date: 2026-11-28
"""
from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import TIMESTAMP

from alembic import op

revision: str = "000000000020"
down_revision: Union[str, None] = "000000000019"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "known_teachers",
        sa.Column("name", sa.String(), primary_key=True),
        sa.Column(
            "first_seen_at",
            TIMESTAMP(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "last_seen_at",
            TIMESTAMP(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.execute(
        """
        INSERT INTO known_teachers (name)
        SELECT DISTINCT teacher FROM timetable_revision_entries
        WHERE teacher IS NOT NULL
          AND btrim(teacher) <> ''
          AND lower(btrim(teacher)) <> 'нет'
        """
    )


def downgrade() -> None:
    op.drop_table("known_teachers")
