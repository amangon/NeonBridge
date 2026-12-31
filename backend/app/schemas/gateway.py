from typing import Any
from pydantic import BaseModel, Field


class DataInsertRequest(BaseModel):
    table: str = Field(min_length=1, max_length=128, pattern="^[a-zA-Z_][a-zA-Z0-9_]*$")
    data: dict[str, Any]
    partition_key: str | None = None
    record_key: str | None = None
    connection_id: str | None = None
    returning: list[str] | None = None


class DataUpdateRequest(BaseModel):
    table: str = Field(min_length=1, max_length=128, pattern="^[a-zA-Z_][a-zA-Z0-9_]*$")
    filters: dict[str, Any] = Field(min_length=1)
    data: dict[str, Any] = Field(min_length=1)
    record_key: str | None = None
    partition_key: str | None = None
    connection_id: str | None = None


class DataDeleteRequest(BaseModel):
    table: str = Field(min_length=1, max_length=128, pattern="^[a-zA-Z_][a-zA-Z0-9_]*$")
    filters: dict[str, Any] = Field(min_length=1)
    record_key: str | None = None
    partition_key: str | None = None
    connection_id: str | None = None


class ParameterizedQueryRequest(BaseModel):
    sql: str = Field(min_length=1, max_length=20000)
    params: list[Any] | dict[str, Any] | None = None
    connection_id: str | None = None
    connection_ids: list[str] | None = None
    read_only: bool = True
    max_rows: int = Field(default=100, ge=1, le=500)


class GatewayEnvelope(BaseModel):
    status: str  # ok | degraded | error
    data: Any = None
    meta: dict[str, Any] = Field(default_factory=dict)
    degraded_databases: list[dict[str, str]] = Field(default_factory=list)
