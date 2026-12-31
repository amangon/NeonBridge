from conftest import signup_and_token


SAMPLE_URI_1 = "postgresql://neon_owner:SecretPass1@ep-alpha-1.us-east-2.aws.neon.tech/billing_a?sslmode=require"
SAMPLE_URI_2 = "postgresql://neon_owner:SecretPass2@ep-beta-2.us-east-2.aws.neon.tech/billing_b?sslmode=require"


def test_connection_crud_never_exposes_credentials(client):
    token, _ = signup_and_token(client, "owner@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    created = client.post(
        "/v1/connections",
        headers=headers,
        json={"name": "Shard Alpha", "connection_uri": SAMPLE_URI_1, "role": "shard", "shard_index": 0},
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert "SecretPass1" not in str(body)
    assert "connection_uri" not in body
    assert "encrypted_connection_uri" not in body
    assert body["host_display"] == "ep-alpha-1.us-east-2.aws.neon.tech"
    assert body["database_name"] == "billing_a"

    conn_id = body["id"]

    # List also hides secrets
    listed = client.get("/v1/connections", headers=headers)
    assert listed.status_code == 200
    assert "SecretPass1" not in listed.text

    # Update metadata
    upd = client.patch(
        f"/v1/connections/{conn_id}",
        headers=headers,
        json={"name": "Primary Alpha", "role": "primary", "notes": "US-East primary"},
    )
    assert upd.status_code == 200
    assert upd.json()["name"] == "Primary Alpha"
    assert upd.json()["role"] == "primary"

    # Disconnect
    disc = client.post(f"/v1/connections/{conn_id}/disconnect", headers=headers)
    assert disc.status_code == 200
    assert disc.json()["is_enabled"] is False
    assert disc.json()["status"] == "disconnected"

    # Delete
    deleted = client.delete(f"/v1/connections/{conn_id}", headers=headers)
    assert deleted.status_code == 204


def test_strict_user_isolation(client):
    tok_a, _ = signup_and_token(client, "usera@example.com")
    tok_b, _ = signup_and_token(client, "userb@example.com")

    conn_a = client.post(
        "/v1/connections",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={"name": "A-DB", "connection_uri": SAMPLE_URI_1},
    ).json()
    key_a = client.post(
        "/v1/api-keys",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={"name": "A-Key"},
    ).json()

    # User B cannot see, edit, disconnect, test, or delete User A's connection
    hb = {"Authorization": f"Bearer {tok_b}"}
    assert client.get("/v1/connections", headers=hb).json() == []
    assert client.get(f"/v1/connections/{conn_a['id']}", headers=hb).status_code == 404
    assert client.patch(f"/v1/connections/{conn_a['id']}", headers=hb, json={"name": "hijack"}).status_code == 404
    assert client.delete(f"/v1/connections/{conn_a['id']}", headers=hb).status_code == 404

    # User B cannot rotate/revoke User A's API key
    assert client.post(f"/v1/api-keys/{key_a['id']}/rotate", headers=hb).status_code == 404
    assert client.post(f"/v1/api-keys/{key_a['id']}/revoke", headers=hb).status_code == 404

    # User B's API key cannot access User A's connection via gateway
    key_b = client.post(
        "/v1/api-keys",
        headers=hb,
        json={"name": "B-Key"},
    ).json()
    client.post(
        "/v1/connections",
        headers=hb,
        json={"name": "B-DB", "connection_uri": SAMPLE_URI_2},
    )
    gw = client.get(
        f"/v1/data/read?table=customers&connection_id={conn_a['id']}",
        headers={"X-API-Key": key_b["api_key"]},
    )
    assert gw.status_code == 403


def test_ssrf_rejected_on_connection_create(client):
    token, _ = signup_and_token(client, "sec@example.com")
    resp = client.post(
        "/v1/connections",
        headers={"Authorization": f"Bearer {token}"},
        json={"name": "BadLocal", "connection_uri": "postgresql://u:p@127.0.0.1:5432/postgres?sslmode=require"},
    )
    assert resp.status_code == 400
