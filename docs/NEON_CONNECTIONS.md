# Neon PostgreSQL Connection Guide

## Connection Strings vs. Neon Management API Keys

NeonBridge connects directly to your PostgreSQL databases using standard **PostgreSQL connection strings**:

```text
postgresql://USER:PASSWORD@ep-your-endpoint.us-east-2.aws.neon.tech/neondb?sslmode=require
```

You do **not** need to paste a Neon Management API key.

## Recommended Neon Settings

- Use a **least-privilege PostgreSQL role** for gateway access rather than a superuser.
- Keep `sslmode=require` enabled (enforced by default when `REQUIRE_SSL_MODE=true`).
- Avoid adding excessive idle polling so Neon Free-plan computes can scale to zero after 5 minutes of inactivity.

## Neon Free Plan Limits Awareness

Verified official Neon Free plan limits:
- Up to **100 projects** per account.
- **1 GB** storage per project and **20 GB total** across all projects on the Free plan.
- **100 CU-hours** compute per project/month (scales to zero after 5 min idle).
- **5 GB** public network transfer (egress) per project/month.
- **6-hour** instant restore history window (use external `pg_dump` backups for production/financial data).

## Distributed Consistency Note

Independent PostgreSQL databases do **not** share cross-database ACID transactions or native SQL joins. Keep tightly related relational rows (such as an invoice and its line items) on the same partition/connection by providing a consistent `partition_key` (e.g., `org_id` or `shop_id`).
