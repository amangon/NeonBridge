import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _uuid() -> str:
    return str(uuid.uuid4())


class LogicalTable(Base):
    """Unified logical table definition synced across a user's connected Neon shards."""
    __tablename__ = "logical_tables"
    __table_args__ = (
        UniqueConstraint("user_id", "table_name", name="uq_user_logical_table_name"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)

    table_name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(String(400), nullable=False, default="")
    primary_key_column: Mapped[str] = mapped_column(String(128), nullable=False, default="id")
    shard_key_column: Mapped[str] = mapped_column(String(128), nullable=False, default="org_id")
    # JSON array of {"name": str, "type": str, "nullable": bool}
    columns_json: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)
