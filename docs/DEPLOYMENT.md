# Deployment Guide

## 1. Generate Production Secrets

```bash
python3 -c "import secrets; print('SECRET_KEY=' + secrets.token_urlsafe(48))"
python3 -c "from cryptography.fernet import Fernet; print('ENCRYPTION_KEY=' + Fernet.generate_key().decode())"
```

Store secrets in your cloud secret manager or deployment environment variables—never commit `.env`.

## 2. Environment Checklist

- `APP_ENV=production`
- `DATABASE_URL=postgresql+psycopg://...` (dedicated control-plane PostgreSQL)
- `ALLOW_PRIVATE_DB_HOSTS=false`
- `REQUIRE_SSL_MODE=true`
- `CORS_ORIGINS=https://your-dashboard-domain.com`
- `API_BASE_URL=https://api.your-domain.com`
- `NEXT_PUBLIC_API_URL=https://api.your-domain.com`
- Configure `SMTP_HOST` / `SMTP_USER` / `SMTP_PASSWORD` for real verification and password-reset emails.

## 3. Migrations & Scaling

- The backend Docker container runs `alembic upgrade head` automatically on startup.
- For multi-replica deployments, replace the in-memory `SlidingWindowRateLimiter` with a shared Redis backing store.
- Terminate TLS at your reverse proxy (Caddy, Nginx, Cloudflare, or cloud load balancer).
