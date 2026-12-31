from conftest import signup_and_token


def test_signup_login_logout_flow(client):
    token, data = signup_and_token(client, "alice@example.com", "AlicePass123!", "Alice")
    assert data["user"]["email"] == "alice@example.com"
    assert data["user"]["is_verified"] is False
    dev_verify = data["dev_verification_token"]
    assert dev_verify

    # Duplicate signup blocked
    dup = client.post(
        "/v1/auth/signup",
        json={"email": "alice@example.com", "password": "AlicePass123!", "full_name": "Alice"},
    )
    assert dup.status_code == 409

    # Verify email
    v_resp = client.post("/v1/auth/verify-email", json={"token": dev_verify})
    assert v_resp.status_code == 200

    # Profile reflects verified
    me = client.get("/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["is_verified"] is True

    # Logout revokes session
    out = client.post("/v1/auth/logout", headers={"Authorization": f"Bearer {token}"})
    assert out.status_code == 200

    after = client.get("/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert after.status_code == 401

    # Login again works
    login_resp = client.post(
        "/v1/auth/login",
        json={"email": "alice@example.com", "password": "AlicePass123!"},
    )
    assert login_resp.status_code == 200
    assert login_resp.json()["access_token"]


def test_forgot_and_reset_password(client):
    token, _ = signup_and_token(client, "bob@example.com", "OldPass123!", "Bob")

    forgot = client.post("/v1/auth/forgot-password", json={"email": "bob@example.com"})
    assert forgot.status_code == 200
    reset_token = forgot.json()["dev_token"]
    assert reset_token

    reset = client.post(
        "/v1/auth/reset-password",
        json={"token": reset_token, "new_password": "NewStrongPass456!"},
    )
    assert reset.status_code == 200

    # Previous session must be revoked after password reset
    me = client.get("/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 401

    # Old password fails, new password succeeds
    bad = client.post("/v1/auth/login", json={"email": "bob@example.com", "password": "OldPass123!"})
    assert bad.status_code == 401
    good = client.post("/v1/auth/login", json={"email": "bob@example.com", "password": "NewStrongPass456!"})
    assert good.status_code == 200


def test_login_invalid_credentials(client):
    signup_and_token(client, "carol@example.com", "CarolPass123!", "Carol")
    resp = client.post("/v1/auth/login", json={"email": "carol@example.com", "password": "wrong"})
    assert resp.status_code == 401
