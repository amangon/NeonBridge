from unittest.mock import patch

from conftest import signup_and_token

URI_TEMPLATE = "postgresql://neon:pass@ep-ldb-{i}.us-east-2.aws.neon.tech/shard_{i}?sslmode=require"


def test_logical_schema_registry_and_isolation(client):
    tok_a, _ = signup_and_token(client, "schemaa@example.com")
    tok_b, _ = signup_and_token(client, "schemab@example.com")
    ha = {"Authorization": f"Bearer {tok_a}"}
    hb = {"Authorization": f"Bearer {tok_b}"}

    created = client.post(
        "/v1/schemas",
        headers=ha,
        json={
            "table_name": "invoices",
            "primary_key_column": "id",
            "shard_key_column": "org_id",
            "columns": [
                {"name": "id", "type": "TEXT", "nullable": False},
                {"name": "org_id", "type": "TEXT", "nullable": False},
                {"name": "total", "type": "NUMERIC(12,2)", "nullable": False},
            ],
        },
    )
    assert created.status_code == 201, created.text
    assert "CREATE TABLE IF NOT EXISTS" in created.json()["ddl"]

    # Duplicate blocked
    dup = client.post(
        "/v1/schemas",
        headers=ha,
        json={
            "table_name": "invoices",
            "primary_key_column": "id",
            "shard_key_column": "org_id",
            "columns": [{"name": "id", "type": "TEXT", "nullable": False}],
        },
    )
    assert dup.status_code == 409

    # User B cannot see or delete User A's logical table
    assert client.get("/v1/schemas", headers=hb).json() == []
    assert client.delete("/v1/schemas/invoices", headers=hb).status_code == 404

    # Invalid SQL type rejected
    bad = client.post(
        "/v1/schemas",
        headers=ha,
        json={
            "table_name": "badtbl",
            "primary_key_column": "id",
            "shard_key_column": "org_id",
            "columns": [{"name": "id", "type": "DROP TABLE", "nullable": False}],
        },
    )
    assert bad.status_code == 400


def test_restful_logical_data_api_and_database_stats(client):
    token, _ = signup_and_token(client, "rest@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    client.post("/v1/connections", headers=headers, json={"name": "Node-1", "connection_uri": URI_TEMPLATE.format(i=1)})
    client.post("/v1/connections", headers=headers, json={"name": "Node-2", "connection_uri": URI_TEMPLATE.format(i=2)})
    key = client.post("/v1/api-keys", headers=headers, json={"name": "Billing App"}).json()["api_key"]
    api_h = {"X-API-Key": key, "Idempotency-Key": "inv-create-1"}

    with patch("app.api.v1.logical_db.execute_insert") as mock_ins:
        mock_ins.return_value = ([{"id": "inv_1", "org_id": "shop_7", "total": 99.0}], 4.0)
        r1 = client.post("/v1/data/invoices", headers=api_h, json={"id": "inv_1", "org_id": "shop_7", "total": 99.0})
        r2 = client.post("/v1/data/invoices", headers=api_h, json={"id": "inv_1", "org_id": "shop_7", "total": 99.0})
        assert r1.status_code == 200
        assert r2.json()["meta"]["idempotent_replay"] is True
        assert mock_ins.call_count == 1

    with patch("app.api.v1.logical_db.scatter_gather_select") as mock_sg:
        mock_sg.return_value = ([{"id": "inv_1", "org_id": "shop_7", "total": 99.0}], [], 5.5)
        listed = client.get("/v1/data/invoices", headers={"X-API-Key": key})
        assert listed.status_code == 200
        assert len(listed.json()["data"]) == 1

        one = client.get("/v1/data/invoices/inv_1", headers={"X-API-Key": key})
        assert one.status_code == 200
        assert one.json()["data"]["id"] == "inv_1"

    with patch("app.api.v1.logical_db.execute_update", return_value=(1, 2.1)):
        upd = client.put("/v1/data/invoices/inv_1", headers={"X-API-Key": key}, json={"total": 120.0})
        assert upd.status_code == 200
        assert upd.json()["data"]["rows_affected"] == 1

    with patch("app.api.v1.logical_db.execute_delete", return_value=(1, 1.9)):
        dele = client.delete("/v1/data/invoices/inv_1", headers={"X-API-Key": key})
        assert dele.status_code == 200
        assert dele.json()["data"]["rows_affected"] == 1

    # Logical stats & health
    stats = client.get("/v1/database/stats", headers={"X-API-Key": key}).json()
    assert stats["connected_storage_nodes"] == 2
    assert "provider_reported_used_bytes" in stats
    assert "configured_capacity_bytes" in stats
    assert "estimated_remaining_bytes" in stats

    health = client.get("/v1/database/health", headers={"X-API-Key": key}).json()
    assert health["node_count"] == 2


def test_storage_aware_auto_spill_skips_full_shard(client):
    token, _ = signup_and_token(client, "spill@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    # Shard 1 is 98% full (980 MB of 1 GB), Shard 2 is 5% full (50 MB of 1 GB)
    s1 = client.post("/v1/connections", headers=headers, json={"name": "FullNode", "connection_uri": URI_TEMPLATE.format(i=1), "storage_limit_bytes": 1000 * 1024 * 1024}).json()
    s2 = client.post("/v1/connections", headers=headers, json={"name": "FreeNode", "connection_uri": URI_TEMPLATE.format(i=2), "storage_limit_bytes": 1000 * 1024 * 1024}).json()

    from app.db.session import SessionLocal
    from app.models.connection import DatabaseConnection

    db = SessionLocal()
    try:
        db.query(DatabaseConnection).filter(DatabaseConnection.id == s1["id"]).update({"storage_used_bytes": 980 * 1024 * 1024})
        db.query(DatabaseConnection).filter(DatabaseConnection.id == s2["id"]).update({"storage_used_bytes": 50 * 1024 * 1024})
        db.commit()
    finally:
        db.close()

    # Every new record locate MUST skip FullNode and route to FreeNode!
    for k in range(10):
        loc = client.get(f"/v1/distribution/locate?table=invoices&partition_key=org_{k}", headers=headers).json()
        assert loc["target_shard_id"] == s2["id"], f"Expected FreeNode for org_{k}, got {loc['target_shard_name']}"

