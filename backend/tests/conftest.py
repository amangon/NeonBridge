import os
import tempfile

import pytest
from fastapi.testclient import TestClient

# Configure isolated test environment before importing app modules
_tmp_db = os.path.join(tempfile.gettempdir(), "neonbridge_test.sqlite")
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp_db}"
os.environ["APP_ENV"] = "test"
os.environ["SECRET_KEY"] = "test-secret-key-for-pytest-only-32bytes"
os.environ["ENCRYPTION_KEY"] = "test-encryption-key-for-pytest-only"
os.environ["AUTH_RATE_LIMIT_PER_MIN"] = "500"
os.environ["BOOTSTRAP_ADMIN_EMAIL"] = "admin@example.com"
os.environ["BOOTSTRAP_ADMIN_PASSWORD"] = "AdminPass123!"

from app.core.rate_limit import rate_limiter
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.main import app


@pytest.fixture(autouse=True)
def reset_state():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    rate_limiter.clear()
    # Re-create bootstrap admin for each test cleanly
    from app.core.security import hash_password
    from app.models.user import User

    db = SessionLocal()
    try:
        db.add(
            User(
                email="admin@example.com",
                password_hash=hash_password("AdminPass123!"),
                full_name="Platform Admin",
                company="NeonBridge",
                role="admin",
                plan="enterprise",
                is_verified=True,
                max_connections=100,
                rate_limit_per_min=5000,
            )
        )
        db.commit()
    finally:
        db.close()
    yield


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def signup_and_token(client: TestClient, email: str, password: str = "StrongPass123!", full_name: str = "Test User") -> tuple[str, dict]:
    resp = client.post(
        "/v1/auth/signup",
        json={"email": email, "password": password, "full_name": full_name, "company": "Acme"},
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    return data["access_token"], data
