from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, String, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Base class for SQLAlchemy models."""


class TbmtHardware(Base):
    __tablename__ = "tbmt_hardware"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ma_tbmt: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    product_type: Mapped[str] = mapped_column(String(255), nullable=False)
    technical_spec_text: Mapped[str] = mapped_column(Text, nullable=False)
    matched_product_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    datasheet_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now()
    )
