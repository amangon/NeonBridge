from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


class ApiKeyCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=300)
    scopes: list[str] = Field(default_factory=lambda: ["read", "write", "delete", "query"])
    allowed_connection_ids: list[str] = Field(default_factory=list)
    rate_limit_per_min: int = Field(default=120, ge=1, le=10000)
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)


class ApiKeyUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=300)
    scopes: list[str] | None = None
    allowed_connection_ids: list[str] | None = None
    rate_limit_per_min: int | None = Field(default=None, ge=1, le=10000)


class ApiKeyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: str = ""
    key_prefix: str
    scopes: str
    allowed_connection_ids: str
    rate_limit_per_min: int
    expires_at: datetime | None = None
    is_revoked: bool
    revoked_at: datetime | None
    last_used_at: datetime | None
    request_count: int
    created_at: datetime


class ApiKeySecretResponse(ApiKeyResponse):
    """Returned ONLY upon key creation or rotation."""
    api_key: str
    unified_endpoint: str
