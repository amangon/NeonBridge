# NeonBridge — Unified Distributed PostgreSQL Backend

<p align="center">
  <strong>Connect multiple independent Neon PostgreSQL databases behind ONE unified logical database, ONE API endpoint, and ONE secure API key.</strong>
</p>

NeonBridge is a multi-tenant SaaS platform that lets users register, connect **1, 10, 20, 100, or 1,000+ independent Neon PostgreSQL databases** (within plan limits), and transparently route reads, writes, updates, deletes, searches, and safe SQL queries through a single gateway API and web dashboard.

> **Neon Free Plan Note:** Official Neon Free plan limits allow up to **100 projects**, **1 GB storage per project**, and **20 GB total account-wide storage** (100 CU-hours compute/project/month, 5 GB egress/project/month, 5-min scale-to-zero, 6-hour restore window). Connecting **10 projects × 1 GB = 10 GB** (or **20 projects × 1 GB = 20 GB**) gives you a legitimate unified pool.

---

## High-Level Architecture

```mermaid
flowchart TB
    subgraph Clients["Client Applications"]
        App["Your Billing / SaaS Backend\n(X-API-Key: nb_live_...)"]
        UI["NeonBridge Dashboard\n(Next.js + TypeScript + Tailwind)"]
    end

    subgraph Gateway["NeonBridge Backend (FastAPI)"]
        Auth["Auth & Tenant Isolation\n(scrypt + JWT + DB Sessions)"]
        KeyAuth["API Key Auth & Rate Limiter\n(SHA-256 Hash + Scopes + Expiry)"]
        Idem["Idempotency Engine\n(Duplicate Write Guard)"]
        Router["Query Router & Consistent Hash Ring\n(100 vnodes + Storage-Aware Auto-Spill)"]
        Explorer["Database Explorer & SQL Workspace\n(Schema-Aware Merge + Cancellation)"]
        PoolMgr["Bounded LRU Pool Manager\n(MAX_ACTIVE_POOLS=32 + Circuit Breaker)"]
    end

    subgraph ControlDB["Control-Plane DB (PostgreSQL / SQLite)"]
        Meta[("users • sessions • connections (encrypted)\napi_keys (hashed) • routing_rules\nshard_record_map • logical_tables\nidempotency_keys • schema_migrations\nrebalance_jobs • query_logs • audit_logs")]
    end

    subgraph DataPlane["Connected Neon PostgreSQL Shards"]
        DB1[("Neon DB 1 (1 GB)")]
        DB2[("Neon DB 2 (1 GB)")]
        DB3[("Neon DB 3 (1 GB)")]
        DBN[("Neon DB N (1 GB)")]
    end

    UI -->|"JWT Bearer"| Auth
    App -->|"X-API-Key"| KeyAuth
    Auth --> Meta
    KeyAuth --> Idem
    Idem --> Router
    Auth --> Explorer
    Explorer --> PoolMgr
    Router --> Meta
    Router --> PoolMgr
    PoolMgr --> DB1
    PoolMgr --> DB2
    PoolMgr --> DB3
    PoolMgr --> DBN
```

---

## Request & Data Distribution Flow

```mermaid
sequenceDiagram
    participant App as External Billing Backend
    participant GW as NeonBridge API (/v1)
    participant CP as Control-Plane DB
    participant Ring as Consistent Hash Ring
    participant Shard as Target Neon DB

    App->>GW: POST /v1/data/invoices (X-API-Key, Idempotency-Key)
    GW->>CP: Verify hashed API key, scopes & rate limit
    GW->>CP: Check Idempotency-Key (replay cached response if duplicate)
    GW->>CP: Check ShardRecordMap & explicit RoutingRules
    GW->>Ring: Filter out shards >= 95% full (Storage-Aware Auto-Spill)
    Ring-->>GW: Select owning shard (colocated by org_id / shard key)
    GW->>Shard: Execute parameterized INSERT via lazy LRU pool
    Shard-->>GW: Returning inserted row
    GW->>CP: Save ShardRecordMap + IdempotencyKey + QueryLog
    GW-->>App: 200 OK (unified JSON response, no DB credentials exposed)
```

---

## Multi-Database Read / Search Flow (Unified Merge)

```mermaid
flowchart LR
    Req["GET /v1/data/search\nor POST /v1/sql/execute"] --> FanOut["Bounded Concurrency Fan-Out\n(ThreadPoolExecutor)"]
    FanOut --> S1["Neon DB 1\n(OK - 12ms)"]
    FanOut --> S2["Neon DB 2\n(OK - 18ms)"]
    FanOut --> S3["Neon DB 3\n(Timeout / Circuit Open)"]
    S1 --> Merge["Schema-Aware Merger\n(Sort + Paginate + Source DB Tag)"]
    S2 --> Merge
    S3 --> Degraded["Partial-Failure Collector"]
    Merge --> Resp["Unified JSON Response\nstatus: degraded\ndegraded_databases: [DB 3]"]
    Degraded --> Resp
```

- **Matching schemas** → rows merged into one unified table with `_source_db_id` and `_source_db_name`.
- **Mismatched schemas** → `schema_mismatch: true` returned with each DB's columns preserved (no silent column loss).
- **One DB offline** → returns `status: "degraded"` instead of crashing the whole request.

---

## Project Structure

```text
NeonBridge/
├── backend/
│   ├── alembic/
│   │   └── versions/
│   │       ├── 0001_initial_schema.py             # Users, sessions, connections, api_keys, logs
│   │       ├── 0002_hub_features.py               # saved_queries, api_key description/expiry
│   │       ├── 0003_distribution_and_idempotency.py # idempotency_keys, rebalance_jobs, migrations, audit_logs
│   │       └── 0004_logical_schemas.py            # logical_tables registry
│   ├── app/
│   │   ├── api/
│   │   │   ├── deps.py                            # JWT, Admin, and API Key auth + rate limiting
│   │   │   └── v1/
│   │   │       ├── auth.py                        # Signup, login, logout, verify, reset, profile
│   │   │       ├── connections.py                 # CRUD, test, disconnect, routing rules
│   │   │       ├── api_keys.py                    # Create, rotate, revoke, scopes, expiration
│   │   │       ├── analytics.py                   # Overview KPIs, storage breakdown, usage, logs
│   │   │       ├── admin.py                       # Platform admin console (no secret exposure)
│   │   │       ├── explorer.py                    # Schemas, tables, columns, indexes, rows, export
│   │   │       ├── sql_workspace.py               # Multi-DB SQL execution, cancel, saved queries
│   │   │       ├── search.py                      # Catalog & record search across shards
│   │   │       ├── distribution.py                # Consistent ring, locate, simulate, rebalance, drift
│   │   │       ├── schemas.py                     # Logical schema registry & DDL sync to shards
│   │   │       ├── gateway.py                     # /v1/data/insert|read|search|update|delete, /v1/query
│   │   │       └── logical_db.py                  # RESTful /v1/data/{table}[/{id}], /v1/database/stats|health
│   │   ├── core/
│   │   │   ├── config.py                          # Pydantic environment settings
│   │   │   ├── security.py                        # scrypt hashing, Fernet encryption, JWT, API key gen
│   │   │   ├── logging.py                         # JSON logging with automatic secret scrubbing
│   │   │   └── rate_limit.py                      # Sliding-window rate limiter
│   │   ├── models/                                # SQLAlchemy 2.x ORM models
│   │   ├── schemas/                               # Pydantic request/response contracts
│   │   └── services/
│   │       ├── consistent_hash.py                 # Consistent hash ring (100 virtual nodes/shard)
│   │       ├── router_engine.py                   # Bounded LRU pools, circuit breaker, auto-spill routing
│   │       ├── gateway_service.py                 # CRUD, scatter-gather search, parameterized queries
│   │       ├── hub_service.py                     # Explorer, schema-aware merge, cancellation, CSV export
│   │       ├── sql_guard.py                       # Identifier validation & dangerous SQL blocker
│   │       ├── ssrf.py                            # Blocks loopback/private/metadata DB targets
│   │       └── email.py                           # SMTP or dev-mode email dispatcher
│   ├── tests/                                     # 29 automated pytest tests
│   ├── Dockerfile
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   └── src/
│       ├── app/
│       │   ├── page.tsx                           # Landing page
│       │   ├── signup/ login/ forgot-password/ reset-password/ verify-email/
│       │   └── dashboard/
│       │       ├── page.tsx                       # Overview KPIs
│       │       ├── connections/                   # Neon DB manager + Add Connection
│       │       ├── explorer/                      # Database Explorer (Data/Columns/Indexes/Constraints)
│       │       ├── sql/                           # Unified Multi-DB SQL Workspace
│       │       ├── search/                        # Multi-DB Catalog & Record Search
│       │       ├── distribution/                  # Shard ring, route locator, rebalance, schema drift
│       │       ├── schemas/                       # Unified Logical Tables & DDL sync
│       │       ├── api-settings/                  # Routing strategy & explicit rules
│       │       ├── api-keys/                      # Key management (create/rotate/revoke/expiry)
│       │       ├── storage/ analytics/ logs/ docs/ billing/ settings/ admin/
│       ├── components/                            # DashboardShell, ConnectionStatusBadge
│       └── lib/                                   # Typed API client & Auth context
├── docs/                                          # Integration, Security, Neon, Deployment guides
├── docker-compose.yml
├── .env.example
└── README.md
```

---

## Core Features

| Area | Capabilities |
|---|---|
| **Auth & Isolation** | Signup, login, logout (DB-backed session revocation), email verification, password reset, `scrypt` password hashing, strict per-user tenant isolation. |
| **Neon Connection Manager** | Connect 1–1,000+ independent Neon PostgreSQL databases using connection strings (never Neon management API keys). Fernet-encrypted at rest, never returned to clients. |
| **Unified API & Auto-Spill** | One endpoint (`/v1` or `/api/v1`) and one hashed API key (`nb_live_...`). Consistent hashing routes writes automatically and skips shards ≥ 95% full. |
| **Database Explorer** | Browse schemas, tables, views, columns, PK/FK, indexes, constraints, server-side paginated data grid, JSON inspector, CSV/JSON export. |
| **Unified SQL Workspace** | Run safe read-only (or explicit write) SQL across 1 or many DBs with cancellation, saved queries, schema-mismatch detection, and CSV/JSON export. |
| **Distribution & Schemas** | Shard pruning locator, rebalance simulator & job tracker, logical schema registry with DDL sync across shards, migration drift detection. |
| **Security & Reliability** | Fernet encryption, SHA-256 key hashing, log scrubbing, SSRF defense, SQL injection guards, sliding-window rate limits, idempotency keys, circuit breakers, bounded LRU pools. |

---

## Unified API Reference

Authenticate external apps with `X-API-Key: nb_live_...` (or `Authorization: Bearer nb_live_...`).

| Method | Endpoint | Scope | Description |
|---|---|---|---|
| `GET` | `/v1/health` | public | Gateway health check |
| `GET` | `/v1/database/stats` | `read` | Unified storage (configured vs provider-reported vs remaining), node counts |
| `GET` | `/v1/database/health` | `read` | Per-node status and circuit breaker state |
| `GET` | `/v1/databases` | `read` | List authorized connected storage nodes |
| `POST` | `/v1/data/{table}` | `write` | Auto-routed insert (supports `Idempotency-Key` header) |
| `GET` | `/v1/data/{table}` | `read` | Unified paginated/sorted listing across shards |
| `GET` | `/v1/data/{table}/{id}` | `read` | Shard-pruned single record lookup |
| `PUT` | `/v1/data/{table}/{id}` | `write` | Routed record update |
| `DELETE` | `/v1/data/{table}/{id}` | `delete` | Routed record delete + routing-map cleanup |
| `GET` | `/v1/data/search` | `read` | Scatter-gather search across shards |
| `POST` | `/v1/query` | `query` | Safe parameterized SQL execution |

### Quick Integration Example (Billing App)

```env
DATABASE_GATEWAY_URL=https://api.your-domain.com/v1
DATABASE_GATEWAY_API_KEY=nb_live_your_generated_key
```

```bash
# Insert invoice (automatically routed to an available shard by org_id)
curl -X POST "$DATABASE_GATEWAY_URL/data/invoices" \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $DATABASE_GATEWAY_API_KEY" \
  -H "Idempotency-Key: inv-1001" \
  -d '{"id":"inv_1001","org_id":"shop_42","customer":"Acme","total":199.50}'

# Read merged invoices across all connected Neon DBs
curl -H "X-API-Key: $DATABASE_GATEWAY_API_KEY" "$DATABASE_GATEWAY_URL/data/invoices?limit=50"

# Check unified logical pool storage & health
curl -H "X-API-Key: $DATABASE_GATEWAY_API_KEY" "$DATABASE_GATEWAY_URL/database/stats"
```

---

## Local Development

```bash
# 1. Backend
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # set DATABASE_URL=sqlite:///./neon_gateway.db for quick dev
alembic upgrade head
uvicorn app.main:app --reload --port 8000

# 2. Frontend
cd frontend
npm install
cp .env.example .env.local
npm run dev
```

Open **http://localhost:3000** (Dashboard) and **http://localhost:8000/docs** (Swagger UI).

---

## Docker Production Deployment

```bash
cp .env.example .env
# Generate strong secrets:
python3 -c "import secrets; print('SECRET_KEY=' + secrets.token_urlsafe(48))"
python3 -c "from cryptography.fernet import Fernet; print('ENCRYPTION_KEY=' + Fernet.generate_key().decode())"

docker compose up -d --build
```

The backend container runs `alembic upgrade head` automatically before starting Uvicorn.

---

## Verification

```bash
# Backend tests (29 tests covering auth, isolation, encryption, SSRF, SQL guard,
# consistent hashing, auto-spill, idempotency, LRU pooling, explorer, search, schemas)
cd backend && .venv/bin/pytest -v

# Frontend typecheck & production build
cd frontend && npx tsc --noEmit && npm run build
```

---

## Documentation

- [Integration Guide](docs/INTEGRATION_GUIDE.md)
- [Neon Connection Guide](docs/NEON_CONNECTIONS.md)
- [Security Architecture](docs/SECURITY.md)
- [Deployment Guide](docs/DEPLOYMENT.md)

## Known Limitations

- Independent Neon PostgreSQL databases do **not** support cross-database ACID transactions or native cross-database SQL JOINs — colocate related rows (e.g. `customers`, `invoices`, `payments`) with the same `org_id` / `shop_id` shard key.
- Rate limiting and query cancellation registries are in-memory per process; swap with Redis when scaling FastAPI horizontally across multiple replicas.
- Automated physical row migration during shard rebalancing is tracked as `RebalanceJob` metadata rather than automatically copying live rows between remote Neon projects.
