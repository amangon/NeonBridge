# Security Architecture

- **Credential Encryption at Rest**: Every database connection string is encrypted using Fernet (`cryptography.fernet`) with `ENCRYPTION_KEY` before being persisted.
- **Zero Plaintext Exposure**: Connection URIs are never returned to the frontend, API responses, or platform administrators.
- **Log Scrubbing**: Structured JSON logging automatically redacts PostgreSQL URIs, `password=...`, bearer tokens, and `nb_live_` API keys.
- **API Key Hashing**: API keys are generated via `secrets.token_urlsafe(32)`, stored strictly as SHA-256 hashes, displayed once at creation/rotation, and support scopes, per-connection restrictions, rate limits, rotation, and revocation.
- **SSRF Protection**: `ssrf.py` blocks private, loopback, link-local, metadata (`169.254.169.254`), and `.internal`/`.local` targets and requires `sslmode=require` by default.
- **SQL Injection & Abuse Defense**: CRUD endpoints quote validated identifiers and parameterize all values. `/v1/query` rejects multi-statement SQL, dangerous DDL/superuser operations, and write CTEs in read-only mode.
- **Tenant Isolation**: Every dashboard and gateway query is scoped to `user_id` and `allowed_connection_ids`. Cross-user access returns `404` (dashboard) or `403` (gateway).
- **Password & Session Security**: Passwords are hashed with memory-hard `scrypt` + per-user random salt. Sessions are backed by server-side `user_sessions` rows so logout and password resets immediately revoke tokens.
