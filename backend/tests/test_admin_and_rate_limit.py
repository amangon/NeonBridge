from conftest import signup_and_token


def test_rate_limiting_enforced(client):
    token, _ = signup_and_token(client, "rl@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    key = client.post(
        "/v1/api-keys",
        headers=headers,
        json={"name": "TightKey", "rate_limit_per_min": 3},
    ).json()["api_key"]

    for _ in range(3):
        assert client.get("/v1/databases", headers={"X-API-Key": key}).status_code == 200
    limited = client.get("/v1/databases", headers={"X-API-Key": key})
    assert limited.status_code == 429
    assert "Retry-After" in limited.headers


def test_admin_access_and_user_management(client):
    user_token, _ = signup_and_token(client, "regular@example.com")

    # Regular user cannot access admin routes
    assert client.get("/v1/admin/overview", headers={"Authorization": f"Bearer {user_token}"}).status_code == 403
    assert client.get("/v1/admin/users", headers={"Authorization": f"Bearer {user_token}"}).status_code == 403

    # Bootstrap admin logs in
    admin_login = client.post(
        "/v1/auth/login",
        json={"email": "admin@example.com", "password": "AdminPass123!"},
    )
    assert admin_login.status_code == 200
    admin_headers = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}

    overview = client.get("/v1/admin/overview", headers=admin_headers)
    assert overview.status_code == 200
    assert overview.json()["total_users"] >= 2

    users = client.get("/v1/admin/users", headers=admin_headers).json()
    # Admin view never contains passwords or API keys
    assert "password_hash" not in str(users)
    target = next(u for u in users if u["email"] == "regular@example.com")

    upd = client.patch(
        f"/v1/admin/users/{target['id']}",
        headers=admin_headers,
        json={"plan": "pro", "max_connections": 50, "rate_limit_per_min": 300},
    )
    assert upd.status_code == 200
    assert upd.json()["plan"] == "pro"
    assert upd.json()["max_connections"] == 50
