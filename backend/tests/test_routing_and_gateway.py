from unittest.mock import patch

from conftest import signup_and_token
from app.services.router_engine import ConnectionPoolManager


URI_TEMPLATE = "postgresql://neon:pass@ep-shard-{i}.us-east-2.aws.neon.tech/shard_{i}?sslmode=require"


def test_deterministic_hash_distribution():
    counts = [0] * 5
    for i in range(500):
        idx = ConnectionPoolManager.deterministic_shard_index(f"user1:invoices:org_{i}", 5)
        counts[idx] += 1
        # Deterministic: same key always maps to same shard
        assert idx == ConnectionPoolManager.deterministic_shard_index(f"user1:invoices:org_{i}", 5)
    # Every shard receives a healthy share
    assert all(c > 60 for c in counts), counts


def test_gateway_insert_search_and_partial_failure_degraded(client):
    token, _ = signup_and_token(client, "gw@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    # Connect 3 shards (no hardcoded 20 limit)
    for i in range(3):
        r = client.post(
            "/v1/connections",
            headers=headers,
            json={"name": f"Shard-{i}", "connection_uri": URI_TEMPLATE.format(i=i), "shard_index": i},
        )
        assert r.status_code == 201

    key = client.post(
        "/v1/api-keys",
        headers=headers,
        json={"name": "Gateway Key", "scopes": ["read", "write", "delete", "query"]},
    ).json()["api_key"]
    gw_headers = {"X-API-Key": key}

    # Mock execute_insert to avoid external network calls
    with patch("app.api.v1.gateway.execute_insert") as mock_ins:
        mock_ins.return_value = ([{"id": "inv_101", "customer": "Acme", "_db_id": "x", "_db_name": "Shard-0"}], 4.2)
        ins_resp = client.post(
            "/v1/data/insert",
            headers=gw_headers,
            json={
                "table": "invoices",
                "partition_key": "org_42",
                "record_key": "inv_101",
                "data": {"id": "inv_101", "customer": "Acme"},
            },
        )
        assert ins_resp.status_code == 200
        assert ins_resp.json()["status"] == "ok"
        assert ins_resp.json()["data"][0]["id"] == "inv_101"

    # Mock scatter_gather_select with 1 degraded database
    with patch("app.api.v1.gateway.scatter_gather_select") as mock_sg:
        mock_sg.return_value = (
            [{"id": "inv_101", "customer": "Acme", "_db_id": "id0", "_db_name": "Shard-0"}],
            [{"connection_id": "id2", "name": "Shard-2", "error": "timeout"}],
            18.5,
        )
        search_resp = client.get(
            "/v1/data/search?table=invoices&column=customer&q=Acm&sort_by=id&sort_dir=asc&limit=10",
            headers=gw_headers,
        )
        assert search_resp.status_code == 200
        body = search_resp.json()
        assert body["status"] == "degraded"
        assert len(body["degraded_databases"]) == 1
        assert body["data"][0]["customer"] == "Acme"

    # Blocked SQL returns 400
    bad_q = client.post(
        "/v1/query",
        headers=gw_headers,
        json={"sql": "DROP DATABASE neondb", "read_only": True},
    )
    assert bad_q.status_code == 400

    # Analytics & logs record the operations
    overview = client.get("/v1/analytics/overview", headers=headers).json()
    assert overview["total_connected_databases"] == 3
    assert overview["api_requests"] >= 3
