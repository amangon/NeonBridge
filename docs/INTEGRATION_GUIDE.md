# External Application Integration Guide

Set two environment variables in your external application:

```env
DATABASE_GATEWAY_URL=https://api.example.com/v1
DATABASE_GATEWAY_API_KEY=your_generated_key
```

## 1. Check Authorized Databases

```bash
curl -H "X-API-Key: $DATABASE_GATEWAY_API_KEY" \
  "$DATABASE_GATEWAY_URL/databases"
```

## 2. Insert a Record (Routed Automatically)

```bash
curl -X POST "$DATABASE_GATEWAY_URL/data/insert" \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $DATABASE_GATEWAY_API_KEY" \
  -d '{
    "table": "invoices",
    "partition_key": "shop_42",
    "record_key": "inv_1001",
    "data": { "id": "inv_1001", "shop_id": "shop_42", "customer": "Acme Corp", "total": 199.50 }
  }'
```

## 3. Unified Search Across Connected Databases

```bash
curl -H "X-API-Key: $DATABASE_GATEWAY_API_KEY" \
  "$DATABASE_GATEWAY_URL/data/search?table=invoices&column=customer&q=Acme&sort_by=id&sort_dir=asc&limit=25"
```

If one connected database is temporarily unavailable, the response returns HTTP `200` with:
```json
{
  "status": "degraded",
  "data": [ ... ],
  "meta": { "count": 12, "queried_databases": 4, "latency_ms": 48.2 },
  "degraded_databases": [ { "connection_id": "...", "name": "Shard-3", "error": "timeout" } ]
}
```

## 4. Safe Parameterized Query

```bash
curl -X POST "$DATABASE_GATEWAY_URL/query" \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $DATABASE_GATEWAY_API_KEY" \
  -d '{
    "sql": "SELECT id, customer, total FROM invoices WHERE shop_id = %s LIMIT 50",
    "params": ["shop_42"],
    "read_only": true
  }'
```

## Python Helper Example

```python
import os, httpx

BASE = os.environ["DATABASE_GATEWAY_URL"]
HEADERS = {"X-API-Key": os.environ["DATABASE_GATEWAY_API_KEY"]}

resp = httpx.get(f"{BASE}/data/read", headers=HEADERS, params={"table": "invoices", "limit": 20})
resp.raise_for_status()
payload = resp.json()
print(payload["status"], len(payload["data"]))
```
