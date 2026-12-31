from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


class AdminUserItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    full_name: str
    company: str
    role: str
    plan: str
    is_active: bool
    is_verified: bool
    max_connections: int
    rate_limit_per_min: int
    connection_count: int = 0
    api_key_count: int = 0
    total_requests: int = 0
    created_at: datetime


class AdminUserUpdateRequest(BaseModel):
    is_active: bool | None = None
    plan: str | None = Field(default=None, pattern="^(free|pro|enterprise)$")
    role: str | None = Field(default=None, pattern="^(user|admin)$")
    max_connections: int | None = Field(default=None, ge=1, le=500)
    rate_limit_per_min: int | None = Field(default=None, ge=1, le=50000)


class AdminOverviewResponse(BaseModel):
    total_users: int
    active_users: int
    total_connections: int
    connected_databases: int
    failed_databases: int
    total_api_keys: int
    total_requests: int
    error_requests: int
    avg_latency_ms: float
    total_storage_used_bytes: int
    total_storage_capacity_bytes: int
    service_status: str
