from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import List
import secrets


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "NeonBridge — Unified Neon Database Gateway"
    APP_ENV: str = "development"  # development | production | test
    DEBUG: bool = False
    API_BASE_URL: str = "http://localhost:8000"
    FRONTEND_URL: str = "http://localhost:3000"
    CORS_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000"

    # Platform control-plane database (PostgreSQL in production; SQLite supported for local dev/tests)
    DATABASE_URL: str = "sqlite:///./neon_gateway.db"

    # Secrets — MUST be overridden via environment variables in production
    SECRET_KEY: str = "dev-insecure-secret-key-change-in-production-" + "0" * 16
    # 32-byte URL-safe base64 Fernet key (or arbitrary passphrase derived via SHA-256)
    ENCRYPTION_KEY: str = "dev-insecure-encryption-key-change-in-production"

    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24  # 24 hours
    EMAIL_VERIFICATION_EXPIRE_HOURS: int = 24
    PASSWORD_RESET_EXPIRE_MINUTES: int = 60

    # Platform limits (configurable — supports 1000+ saved connections with bounded active pools)
    DEFAULT_MAX_CONNECTIONS_PER_USER: int = 1000
    MAX_ACTIVE_POOLS: int = 32
    POOL_MAX_SIZE_PER_DB: int = 3
    POOL_IDLE_SECONDS: float = 60.0
    MAX_REQUEST_BODY_BYTES: int = 2 * 1024 * 1024  # 2 MB
    DEFAULT_QUERY_TIMEOUT_SECONDS: float = 10.0
    MAX_QUERY_ROWS: int = 1000
    MAX_CONCURRENT_DB_QUERIES: int = 8
    MAX_RETRIES: int = 2
    CIRCUIT_BREAKER_THRESHOLD: int = 3
    CIRCUIT_BREAKER_RESET_SECONDS: int = 30

    # Rate limits (requests per minute)
    DEFAULT_RATE_LIMIT_PER_MIN: int = 120
    AUTH_RATE_LIMIT_PER_MIN: int = 30

    # Security / SSRF
    ALLOW_PRIVATE_DB_HOSTS: bool = False
    REQUIRE_SSL_MODE: bool = True

    # Email settings (if SMTP_HOST is empty, emails are written to structured dev log)
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = "noreply@neonbridge.local"
    SMTP_USE_TLS: bool = True

    # Optional bootstrap admin account
    BOOTSTRAP_ADMIN_EMAIL: str = ""
    BOOTSTRAP_ADMIN_PASSWORD: str = ""

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def is_production(self) -> bool:
        return self.APP_ENV.lower() == "production"


settings = Settings()
