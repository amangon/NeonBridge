from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


ALLOWED_ROLES = "^(primary|shard|read_replica|archive|analytics)$"


class ConnectionCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    connection_uri: str = Field(min_length=12, max_length=2048)
    role: str = Field(default="shard", pattern=ALLOWED_ROLES)
    shard_index: int | None = Field(default=None, ge=0, le=10000)
    storage_limit_bytes: int = Field(default=1024 * 1024 * 1024, ge=1024 * 1024)  # default 1 GB
    notes: str = Field(default="", max_length=500)
    tags: str = Field(default="", max_length=255)
    test_before_save: bool = False


class ConnectionUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    role: str | None = Field(default=None, pattern=ALLOWED_ROLES)
    shard_index: int | None = Field(default=None, ge=0, le=10000)
    storage_limit_bytes: int | None = Field(default=None, ge=1024 * 1024)
    is_enabled: bool | None = None
    notes: str | None = Field(default=None, max_length=500)
    tags: str | None = Field(default=None, max_length=255)
    # Optional rotation of the encrypted URI
    connection_uri: str | None = Field(default=None, min_length=12, max_length=2048)


class ConnectionTestRequest(BaseModel):
    connection_uri: str = Field(min_length=12, max_length=2048)


class ConnectionResponse(BaseModel):
    """Safe representation of a database connection — NEVER includes connection URI or password."""
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    role: str
    shard_index: int | None
    host_display: str
    port_display: int
    database_name: str
    ssl_mode: str
    is_enabled: bool
    status: str
    last_error: str | None
    last_checked_at: datetime | None
    latency_ms: float | None
    storage_used_bytes: int
    storage_limit_bytes: int
    table_count: int
    row_count_estimate: int
    pg_version: str | None
    notes: str
    tags: str
    created_at: datetime
    updated_at: datetime


class ConnectionTestResponse(BaseModel):
    ok: bool
    status: str
    latency_ms: float | None = None
    pg_version: str | None = None
    storage_used_bytes: int | None = None
    table_count: int | None = None
    row_count_estimate: int | None = None
    host_display: str | None = None
    database_name: str | None = None
    error: str | None = None


class RoutingRuleCreateRequest(BaseModel):
    connection_id: str
    table_name: str = Field(min_length=1, max_length=128, pattern="^[a-zA-Z_][a-zA-Z0-9_]*$")
    partition_value: str = Field(default="*", min_length=1, max_length=128)
    priority: int = Field(default=100, ge=1, le=1000)


class RoutingRuleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    connection_id: str
    table_name: str
    partition_value: str
    priority: int
    created_at: datetime
