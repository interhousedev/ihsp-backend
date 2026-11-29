"""ORM model of id.profile_privacy."""

from datetime import datetime
from uuid import UUID

from app.shared.db.base import Base, TimestampMixin

from sqlalchemy import Boolean, DateTime, ForeignKey, Text, Uuid, false, true
from sqlalchemy.orm import Mapped, mapped_column


class ProfilePrivacyRow(TimestampMixin, Base):
    """A student's profile privacy; no row means the defaults."""

    __tablename__ = "profile_privacy"
    __table_args__ = ({"schema": "id"},)

    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("id.users.id", ondelete="CASCADE"), primary_key=True
    )
    show_photo: Mapped[bool] = mapped_column(Boolean, server_default=false())
    show_certificates: Mapped[bool] = mapped_column(Boolean, server_default=true())
    show_courses: Mapped[bool] = mapped_column(Boolean, server_default=true())
    show_badges: Mapped[bool] = mapped_column(Boolean, server_default=true())
    discoverable: Mapped[bool] = mapped_column(Boolean, server_default=true())
    interests: Mapped[str] = mapped_column(Text, server_default="")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
