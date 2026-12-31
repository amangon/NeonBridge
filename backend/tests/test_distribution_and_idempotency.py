from unittest.mock import patch

from conftest import signup_and_token
from app.services.consistent_hash import ConsistentHashRing


URI_TEMPLATE = "postgresql://neon:pass@ep-dist-{i}.us-east-2.aws.neon.tech/shard_{i}?sslmode=require"


def test_consistent_hash_ring_minimal_remapping():
    keys = [f"org_{i}" for i in range(1000)]
    ring_4 = ConsistentHashRing(["s1", "s2", "s3", "s4"], vnodes=100)
    plan_4 = ring_4.get_distribution_plan(keys)

    ring_5 = ConsistentHashRing(["s1", "s2", "s3", "s4", "s5"], vnodes=100)
    plan_5 = ring_5.get_distribution_plan(keys)

    moved = sum(1 for k in keys if plan_4[k] != plan_5[k])
    # Adding a 5th shard should move roughly ~20% (definitely far less than modulo's ~80%)
    assert 100 <= moved <= 350, f"Unexpected moved count: {moved}"


def test_idempotency_key_prevents_duplicate_writes(client):
    token, _ = signup_and_token(client, "idem@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    client.post("/v1/connections", headers=headers, json={"name": "Shard-A", "connection_uri": URI_TEMPLATE.format(i=1)})
    api_key = client.post("/v1/api-keys", headers=headers, json={"name": "IdemKey"}).json()["api_key"]

    gw_headers = {"X-API-Key": api_key, "Idempotency-Key": "req-abc-123"}
    body = {"table": "payments", "partition_key": "org_1", "record_key": "pay_1", "data": {"id": "pay_1", "amount": 50}}

    with patch("app.api.v1.gateway.execute_insert") as mock_ins:
        mock_ins.return_value = ([{"id": "pay_1", "amount": 50, "_db_id": "x", "_db_name": "Shard-A"}], 3.1)
        r1 = client.post("/v1/data/insert", headers=gw_headers, json=body)
        r2 = client.post("/v1/data/insert", headers=gw_headers, json=body)
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert r2.json()["meta"]["idempotent_replay"] is True
        # Underlying insert MUST execute only once
        assert mock_ins.call_count == 1

    # Reusing same key with different payload -> 409 Conflict
    diff = {"table": "payments", "partition_key": "org_1", "record_key": "pay_2", "data": {"id": "pay_2", "amount": 99}}
    r3 = client.post("/v1/data/insert", headers=gw_headers, json=diff)
    assert r3.status_code == 409


def test_distribution_locate_rebalance_and_schema_drift(client):
    token, _ = signup_and_token(client, "dist@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    s1 = client.post("/v1/connections", headers=headers, json={"name": "S1", "connection_uri": URI_TEMPLATE.format(i=1)}).json()
    s2 = client.post("/v1/connections", headers=headers, json={"name": "S2", "connection_uri": URI_TEMPLATE.format(i=2)}).json()

    # Shard pruning locator returns deterministic single shard
    loc1 = client.get("/v1/distribution/locate?table=invoices&partition_key=shop_9", headers=headers).json()
    loc2 = client.get("/v1/distribution/locate?table=invoices&partition_key=shop_9", headers=headers).json()
    assert loc1["target_shard_id"] == loc2["target_shard_id"]
    assert loc1["pruned_shards_skipped"] == 1

    # Distribution overview
    ov = client.get("/v1/distribution/overview", headers=headers).json()
    assert ov["total_shards"] == 2
    assert ov["enabled_shards"] == 2

    # Rebalance simulate & job
    sim = client.post("/v1/distribution/simulate", headers=headers).json()
    assert sim["total_keys_evaluated"] == 0
    job = client.post("/v1/distribution/rebalance", headers=headers).json()
    assert job["status"] == "completed"
    assert len(client.get("/v1/distribution/jobs", headers=headers).json()) == 1

    # Migration recorded on only S1 -> drift detected!
    client.post(
        "/v1/distribution/migrations/record",
        headers=headers,
        json={"version": "v001_init", "connection_ids": [s1["id"]], "status": "applied"},
    )
    drift = client.get("/v1/distribution/schema-consistency", headers=headers).json()
    assert drift["drift_detected"] is True
    assert drift["in_sync"] is False

    # Record same migration on S2 -> all shards in sync!
    client.post(
        "/v1/distribution/migrations/record",
        headers=headers,
        json={"version": "v001_init", "connection_ids": [s2["id"]], "status": "applied"},
    )
    synced = client.get("/v1/distribution/schema-consistency", headers=headers).json()
    assert synced["drift_detected"] is False
    assert synced["in_sync"] is True

    # Audit logs recorded
    audits = client.get("/v1/distribution/audit-logs", headers=headers).json()
    assert len(audits) >= 2
