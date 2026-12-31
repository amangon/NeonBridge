import uuid
from datetime import datetime, timezone

from sqlalchemy import BigInteger, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _uuid() -> str:
    return str(uuid.uuid4())


class DatabaseConnection(Base):
    __tablename__ = "database_connections"
    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_user_connection_name"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="shard")  # primary | shard | read_replica | archive | analytics
    shard_index: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Encrypted PostgreSQL connection URI (Fernet ciphertext). NEVER returned to clients.
    encrypted_connection_uri: Mapped[str] = mapped_column(Text, nullable=False)

    # Safe, non-secret display metadata parsed from URI
    host_display: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    port_display: Mapped[int] = mapped_column(Integer, nullable=False, default=5432)
    database_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    ssl_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="require")

    # Connection state
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="unknown")  # connected | degraded | error | disconnected | unknown
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Telemetry / capacity (bytes)
    latency_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    storage_used_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    storage_limit_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1024 * 1024 * 1024)  # 1 GB default (Neon Free per-project)
    table_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    row_count_estimate: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    pg_version: Mapped[str | None] = mapped_column(String(120), nullable=True)

    notes: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    tags: Mapped[str] = mapped_column(String(255), nullable=False, default="")

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)

    owner = relationship("User", back_populates="connections")


class RoutingRule(Base):
    """Explicit user-defined routing rule mapping a table or tenant prefix to a connection."""
    __tablename__ = "routing_rules"
    __table_args__ = (
        UniqueConstraint("user_id", "table_name", "partition_value", name="uq_routing_rule_key"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    connection_id: Mapped[str] = mapped_column(String(36), ForeignKey("database_connections.id", ondelete="CASCADE"), index=True, nullable=False)

    table_name: Mapped[str] = mapped_column(String(128), nullable=False)
    partition_value: Mapped[str] = mapped_column(String(128), nullable=False, default="*")
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class ShardRecordMap(Base):
    """Metadata registry tracking which connected database owns a given record key."""
    __tablename__ = "shard_record_map"
    __table_args__ = (
        UniqueConstraint("user_id", "table_name", "record_key", name="uq_shard_record_key"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    connection_id: Mapped[str] = mapped_column(String(36), ForeignKey("database_connections.id", ondelete="CASCADE"), index=True, nullable=False)

    table_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    record_key: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    partition_key: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
