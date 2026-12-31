from conftest import signup_and_token


def test_api_key_lifecycle_rotate_and_revoke(client):
    token, _ = signup_and_token(client, "keys@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    created = client.post(
        "/v1/api-keys",
        headers=headers,
        json={"name": "Backend App", "scopes": ["read", "write"]},
    )
    assert created.status_code == 201
    key_data = created.json()
    old_secret = key_data["api_key"]
    key_id = key_data["id"]
    assert old_secret.startswith("nb_live_")
    assert key_data["unified_endpoint"].endswith("/v1")

    # Listing does NOT expose plaintext secret
    listed = client.get("/v1/api-keys", headers=headers).json()
    assert len(listed) == 1
    assert "api_key" not in listed[0]
    assert old_secret not in str(listed)

    # Authenticate with key
    gw_ok = client.get("/v1/databases", headers={"X-API-Key": old_secret})
    assert gw_ok.status_code == 200

    # Scope enforcement: 'query' scope missing -> 403
    gw_forbidden = client.post(
        "/v1/query",
        headers={"X-API-Key": old_secret},
        json={"sql": "SELECT 1", "read_only": True},
    )
    assert gw_forbidden.status_code == 403

    # Rotate key -> old secret fails, new secret works
    rotated = client.post(f"/v1/api-keys/{key_id}/rotate", headers=headers)
    assert rotated.status_code == 200
    new_secret = rotated.json()["api_key"]
    assert new_secret != old_secret

    assert client.get("/v1/databases", headers={"X-API-Key": old_secret}).status_code == 401
    assert client.get("/v1/databases", headers={"X-API-Key": new_secret}).status_code == 200

    # Revoke key -> new secret fails
    revoked = client.post(f"/v1/api-keys/{key_id}/revoke", headers=headers)
    assert revoked.status_code == 200
    assert revoked.json()["is_revoked"] is True
    assert client.get("/v1/databases", headers={"X-API-Key": new_secret}).status_code == 401
