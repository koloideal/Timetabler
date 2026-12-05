"""users.groups ARRAY(String) -> bigint[]

Revision ID: 000000000028
Revises: 000000000027
Create Date: 2026-12-05
"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "000000000028"
down_revision: Union[str, None] = "000000000027"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column("users", "groups", server_default=None)
    op.alter_column(
        "users",
        "groups",
        existing_type=sa.ARRAY(sa.String()),
        type_=sa.ARRAY(sa.BigInteger()),
        postgresql_using="groups::bigint[]",
    )
    op.alter_column("users", "groups", server_default="{}")


def downgrade() -> None:
    op.alter_column("users", "groups", server_default=None)
    op.alter_column(
        "users",
        "groups",
        existing_type=sa.ARRAY(sa.BigInteger()),
        type_=sa.ARRAY(sa.String()),
        postgresql_using="groups::varchar[]",
    )
    op.alter_column("users", "groups", server_default="{}")
