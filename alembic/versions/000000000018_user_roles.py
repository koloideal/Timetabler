"""user roles and per-group subgroup modes

Revision ID: 000000000018
Revises: 000000000017
Create Date: 2026-11-28
"""
from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision: str = "000000000018"
down_revision: Union[str, None] = "000000000017"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("role", sa.String(), nullable=True))
    op.add_column("users", sa.Column("self_teacher", sa.String(), nullable=True))
    op.add_column(
        "users",
        sa.Column(
            "subgroup_modes", JSONB(), nullable=False, server_default="{}"
        ),
    )
    # переносим глобальный режим подгруппы в per-group карту для всех групп юзера
    op.execute(
        """
        UPDATE users
        SET subgroup_modes = (
            SELECT jsonb_object_agg(g, users.subgroup_mode)
            FROM unnest(users.groups) AS g
        )
        WHERE subgroup_mode IN ('1', '2')
        """
    )
    op.drop_column("users", "subgroup_mode")


def downgrade() -> None:
    op.add_column(
        "users",
        sa.Column("subgroup_mode", sa.String(), nullable=False, server_default="a"),
    )
    op.drop_column("users", "subgroup_modes")
    op.drop_column("users", "self_teacher")
    op.drop_column("users", "role")
