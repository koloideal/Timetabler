from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, ForeignKey, Integer, String, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TIMESTAMP
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class User(Base):
    __tablename__ = "users"

    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    username: Mapped[str | None] = mapped_column(String, nullable=True)
    main_group: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("study_groups.group_id", ondelete="SET NULL"), nullable=True
    )
    is_banned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    bot_blocked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    notifications_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    groups: Mapped[list[str]] = mapped_column(ARRAY(String), nullable=False, default=list, server_default="{}")
    teachers: Mapped[list[str]] = mapped_column(ARRAY(String), nullable=False, default=list, server_default="{}")
    subgroup_modes: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    role: Mapped[str | None] = mapped_column(String, nullable=True)
    self_teacher: Mapped[str | None] = mapped_column(String, nullable=True)
    pin_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    pinned_message_ids: Mapped[list[int]] = mapped_column(ARRAY(BigInteger), nullable=False, default=list, server_default="{}")
    xlsx_recipient: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    last_seen_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True), nullable=True)
    button_clicks: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    start_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    def __repr__(self) -> str:
        return f"<User(user_id={self.user_id}, username='{self.username}', groups={self.groups})>"
