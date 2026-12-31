from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from conftest import signup_and_token
from app.core.config import settings
from app.core.security import encrypt_secret
from app.db.session import SessionLocal
from app.models.api_key import ApiKey
from app.models.connection import DatabaseConnection
from app.services.hub_service import (
    cancel_execution,
    merge_multi_db_results,
    register_execution,
    rows_to_csv,
    unregister_execution,
)
from app.services.router_engine import ConnectionPoolManager


URI_TEMPLATE = "postgresql://neon:pass@ep-hub-{i}.us-east-2.aws.neon.tech/db_{i}?sslmode=require"


def test_lru_bounded_pool_eviction_for_large_connection_counts():
    mgr = ConnectionPoolManager()
    orig_max = settings.MAX_ACTIVE_POOLS
    settings.MAX_ACTIVE_POOLS = 3
    closed_pools = []

    def make_fake_pool(**kwargs):
        p = MagicMock()
        p.close.side_effect = lambda: closed_pools.append(kwargs["conninfo"])
        return p

    try:
        with patch("app.services.router_engine.ConnectionPool", side_effect=make_fake_pool):
            for i in range(6):
                c = DatabaseConnection(
                    id=f"conn-{i}",
                    user_id="u1",
                    name=f"DB-{i}",
                    encrypted_connection_uri=encrypt_secret(URI_TEMPLATE.format(i=i)),
                )
                mgr.get_pool(c)
                assert mgr.active_pool_count <= 3
            # 3 oldest pools must have been evicted & closed
            assert len(closed_pools) == 3
            assert mgr.active_pool_count == 3
    finally:
        settings.MAX_ACTIVE_POOLS = orig_max
        mgr.close_all()


def test_merge_matching_schemas_and_detect_mismatch():
    matching = [
        {"connection_id": "c1", "name": "DB-1", "status": "success", "columns": ["id", "name"], "rows": [{"id": 1, "name": "A"}]},
        {"connection_id": "c2", "name": "DB-2", "status": "success", "columns": ["id", "name"], "rows": [{"id": 2, "name": "B"}]},
    ]
    merged = merge_multi_db_results(matching)
    assert merged["schema_mismatch"] is False
    assert merged["total_rows"] == 2
    assert merged["unified_rows"][0]["_source_db_name"] == "DB-1"
    assert merged["unified_rows"][1]["_source_db_name"] == "DB-2"

    mismatch = [
        {"connection_id": "c1", "name": "DB-1", "status": "success", "columns": ["id", "name"], "rows": [{"id": 1, "name": "A"}]},
        {"connection_id": "c2", "name": "DB-2", "status": "success", "columns": ["id", "email"], "rows": [{"id": 2, "email": "b@x.com"}]},
    ]
    res = merge_multi_db_results(mismatch)
    assert res["schema_mismatch"] is True
    assert res["unified_rows"] == []
    assert len(res["schema_details"]) == 2


def test_csv_export_helper():
    csv_out = rows_to_csv([{"id": 1, "name": "Alice"}, {"id": 2, "name": "Bob"}], ["id", "name"])
    lines = [l.strip() for l in csv_out.strip().splitlines()]
    assert lines[0] == "id,name"
    assert lines[1] == "1,Alice"
    assert lines[2] == "2,Bob"


def test_saved_queries_crud_and_user_isolation(client):
    tok_a, _ = signup_and_token(client, "sqla@example.com")
    tok_b, _ = signup_and_token(client, "sqlb@example.com")
    ha = {"Authorization": f"Bearer {tok_a}"}
    hb = {"Authorization": f"Bearer {tok_b}"}

    created = client.post(
        "/v1/sql/saved",
        headers=ha,
        json={"name": "List Customers", "sql": "SELECT id, name FROM customers LIMIT 10", "read_only": True},
    )
    assert created.status_code == 201
    qid = created.json()["id"]

    # User A sees it, User B does not
    assert len(client.get("/v1/sql/saved", headers=ha).json()) == 1
    assert client.get("/v1/sql/saved", headers=hb).json() == []
    assert client.delete(f"/v1/sql/saved/{qid}", headers=hb).status_code == 404
    assert client.delete(f"/v1/sql/saved/{qid}", headers=ha).status_code == 204


def test_sql_execution_cancellation_and_export(client):
    token, _ = signup_and_token(client, "exec@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    c1 = client.post("/v1/connections", headers=headers, json={"name": "East", "connection_uri": URI_TEMPLATE.format(i=1)}).json()
    c2 = client.post("/v1/connections", headers=headers, json={"name": "West", "connection_uri": URI_TEMPLATE.format(i=2)}).json()

    eid, ev = register_execution()
    assert cancel_execution(eid) is True
    assert ev.is_set()
    unregister_execution(eid)

    fake_result = {
        "execution_id": "e1",
        "status": "partial_failure",
        "read_only": True,
        "duration_ms": 12.4,
        "databases_queried": 2,
        "databases_succeeded": 1,
        "databases_failed": 1,
        "schema_mismatch": False,
        "columns": ["id", "name"],
        "unified_rows": [{"id": 1, "name": "Acme", "_source_db_id": c1["id"], "_source_db_name": "East"}],
        "total_rows": 1,
        "per_database_results": [],
        "degraded_databases": [{"connection_id": c2["id"], "name": "West", "error": "timeout"}],
    }
    with patch("app.api.v1.sql_workspace.execute_multi_db_sql", return_value=fake_result):
        resp = client.post(
            "/v1/sql/execute",
            headers=headers,
            json={"sql": "SELECT id, name FROM customers", "connection_ids": [c1["id"], c2["id"]]},
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "partial_failure"
        assert resp.json()["total_rows"] == 1

    # Export CSV endpoint
    exp = client.post(
        "/v1/sql/export",
        headers=headers,
        json={"rows": fake_result["unified_rows"], "columns": ["id", "name"], "format": "csv", "filename": "test_out"},
    )
    assert exp.status_code == 200
    assert "text/csv" in exp.headers["content-type"]
    assert "1,Acme" in exp.text


def test_api_key_expiration_and_api_v1_alias(client):
    token, _ = signup_and_token(client, "exp@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    key = client.post(
        "/v1/api-keys",
        headers=headers,
        json={"name": "Expiring Key", "description": "Temp access", "expires_in_days": 7},
    ).json()
    assert key["description"] == "Temp access"
    assert key["expires_at"] is not None

    # /api/v1 alias works identically to /v1
    assert client.get("/api/v1/databases", headers={"X-API-Key": key["api_key"]}).status_code == 200

    # Force expiration in DB
    db = SessionLocal()
    try:
        k = db.query(ApiKey).filter(ApiKey.id == key["id"]).first()
        k.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        db.commit()
    finally:
        db.close()

    assert client.get("/v1/databases", headers={"X-API-Key": key["api_key"]}).status_code == 401


def test_catalog_and_record_search_endpoints(client):
    token, _ = signup_and_token(client, "srch@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    c1 = client.post("/v1/connections", headers=headers, json={"name": "ShardA", "connection_uri": URI_TEMPLATE.format(i=10)}).json()

    with patch("app.api.v1.search.search_catalog_across_dbs") as mock_cat:
        mock_cat.return_value = {"status": "ok", "query": "inv", "count": 1, "matches": [{"table": "invoices"}], "degraded_databases": [], "duration_ms": 5.0}
        r = client.post("/v1/search/catalog", headers=headers, json={"query": "inv", "connection_ids": [c1["id"]]})
        assert r.status_code == 200
        assert r.json()["count"] == 1

    with patch("app.api.v1.search.scatter_gather_select") as mock_rec:
        mock_rec.return_value = ([{"id": 1, "name": "Acme"}], [], 7.2)
        r = client.post(
            "/v1/search/records",
            headers=headers,
            json={"table": "customers", "column": "name", "query": "Acme", "connection_ids": [c1["id"]]},
        )
        assert r.status_code == 200
        assert r.json()["count"] == 1
