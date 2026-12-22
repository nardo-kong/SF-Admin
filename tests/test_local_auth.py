import pytest
from fastapi.testclient import TestClient

from app.local_auth import authenticate, create_user, hash_password, verify_password


@pytest.fixture()
def client():
    from app.main import app

    with TestClient(app) as c:
        yield c


def test_password_roundtrip():
    stored = hash_password("secret")
    assert verify_password("secret", stored)
    assert not verify_password("other", stored)


def test_login_local_demo(client: TestClient):
    bad = client.post("/api/auth/login", json={"username": "demo", "password": "nope"})
    assert bad.status_code == 401
    ok = client.post("/api/auth/login", json={"username": "demo", "password": "demo"})
    assert ok.status_code == 200
    assert ok.json()["username"] == "demo"
    assert authenticate("demo", "demo") == "demo"
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json() == {"authenticated": True, "username": "demo"}


def test_login_does_not_accept_sf_fields(client: TestClient):
    create_user("ada", "pw", created_by="test")
    r = client.post(
        "/api/auth/login",
        json={
            "username": "ada",
            "password": "pw",
            "api_host": "https://ignored.example",
            "company_id": "IGNORED",
        },
    )
    assert r.status_code == 200


def test_create_user_requires_login(client: TestClient):
    r = client.post("/api/auth/users", json={"username": "bob", "password": "x"})
    assert r.status_code == 401
    client.post("/api/auth/login", json={"username": "demo", "password": "demo"})
    created = client.post("/api/auth/users", json={"username": "bob", "password": "x"})
    assert created.status_code == 201
    assert client.post("/api/auth/login", json={"username": "bob", "password": "x"}).status_code == 200
