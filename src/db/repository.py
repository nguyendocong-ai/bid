from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import asc, desc, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.db.models import TbmtHardware


@dataclass(frozen=True)
class TbmtInsertData:
    ma_tbmt: str
    title: str
    product_type: str
    technical_spec_text: str
    matched_product_name: str | None
    datasheet_url: str | None
    source_url: str


@dataclass(frozen=True)
class TbmtQueryFilters:
    ma_tbmt: str | None = None
    product_type: str | None = None
    matched_product_name: str | None = None
    from_date: datetime | None = None
    to_date: datetime | None = None


@dataclass(frozen=True)
class TbmtRecord:
    id: int
    ma_tbmt: str
    title: str
    product_type: str
    technical_spec_text: str
    matched_product_name: str | None
    datasheet_url: str | None
    source_url: str
    created_at: datetime

    def to_dict(self) -> dict[str, str | int | None]:
        return {
            "id": self.id,
            "ma_tbmt": self.ma_tbmt,
            "title": self.title,
            "product_type": self.product_type,
            "technical_spec_text": self.technical_spec_text,
            "matched_product_name": self.matched_product_name,
            "datasheet_url": self.datasheet_url,
            "source_url": self.source_url,
            "created_at": self.created_at.isoformat(),
        }


class TbmtHardwareRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def exists_ma_tbmt(self, ma_tbmt: str) -> bool:
        stmt = select(TbmtHardware.id).where(TbmtHardware.ma_tbmt == ma_tbmt)
        return self._session.execute(stmt).first() is not None

    def insert_record(self, item: TbmtInsertData) -> bool:
        if self.exists_ma_tbmt(item.ma_tbmt):
            return False
        row = TbmtHardware(
            ma_tbmt=item.ma_tbmt,
            title=item.title,
            product_type=item.product_type,
            technical_spec_text=item.technical_spec_text,
            matched_product_name=item.matched_product_name,
            datasheet_url=item.datasheet_url,
            source_url=item.source_url,
        )
        self._session.add(row)
        try:
            self._session.commit()
            return True
        except IntegrityError:
            self._session.rollback()
            return False

    def close(self) -> None:
        self._session.close()

    def get_by_id(self, item_id: int) -> TbmtRecord | None:
        stmt = select(TbmtHardware).where(TbmtHardware.id == item_id)
        row = self._session.execute(stmt).scalar_one_or_none()
        if row is None:
            return None
        return self._to_record(row)

    def list_records(
        self,
        filters: TbmtQueryFilters,
        page: int,
        page_size: int,
        sort_direction: str = "desc",
    ) -> tuple[list[TbmtRecord], int]:
        page = max(1, page)
        page_size = max(1, page_size)

        row_stmt = select(TbmtHardware)
        count_stmt = select(func.count(TbmtHardware.id))

        conditions = self._build_filter_conditions(filters)
        if conditions:
            row_stmt = row_stmt.where(*conditions)
            count_stmt = count_stmt.where(*conditions)

        order_clause = desc(TbmtHardware.created_at) if sort_direction.lower() != "asc" else asc(TbmtHardware.created_at)
        row_stmt = row_stmt.order_by(order_clause).offset((page - 1) * page_size).limit(page_size)

        rows = self._session.execute(row_stmt).scalars().all()
        total_items = int(self._session.execute(count_stmt).scalar_one() or 0)
        return [self._to_record(row) for row in rows], total_items

    @staticmethod
    def _build_filter_conditions(filters: TbmtQueryFilters) -> list:
        conditions = []
        if filters.ma_tbmt:
            conditions.append(TbmtHardware.ma_tbmt.ilike(f"%{filters.ma_tbmt.strip()}%"))
        if filters.product_type:
            conditions.append(TbmtHardware.product_type.ilike(f"%{filters.product_type.strip()}%"))
        if filters.matched_product_name:
            conditions.append(TbmtHardware.matched_product_name.ilike(f"%{filters.matched_product_name.strip()}%"))
        if filters.from_date:
            conditions.append(TbmtHardware.created_at >= filters.from_date)
        if filters.to_date:
            inclusive_end = filters.to_date + timedelta(days=1)
            conditions.append(TbmtHardware.created_at < inclusive_end)
        return conditions

    @staticmethod
    def _to_record(row: TbmtHardware) -> TbmtRecord:
        return TbmtRecord(
            id=row.id,
            ma_tbmt=row.ma_tbmt,
            title=row.title,
            product_type=row.product_type,
            technical_spec_text=row.technical_spec_text,
            matched_product_name=row.matched_product_name,
            datasheet_url=row.datasheet_url,
            source_url=row.source_url,
            created_at=row.created_at,
        )
