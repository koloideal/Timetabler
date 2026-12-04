from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, CheckConstraint, String, func
from sqlalchemy.dialects.postgresql import ARRAY, TIMESTAMP
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class GroupChat(Base):
    __tablename__ = "group_chats"

    chat_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    title: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False, default="not_configured", server_default="not_configured")
    study_groups: Mapped[list[int]] = mapped_column(ARRAY(BigInteger), nullable=False, default=list, server_default="{}")
    pin_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    pinned_message_ids: Mapped[list[int]] = mapped_column(ARRAY(BigInteger), nullable=False, default=list, server_default="{}")
    added_by_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    configured_by_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    __table_args__ = (
        CheckConstraint("status IN ('active', 'not_configured', 'disabled')", name="ck_group_chats_status"),
    )

    created_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())

    def __repr__(self) -> str:
        return f"<GroupChat(chat_id={self.chat_id}, title='{self.title}', status='{self.status}')>"
