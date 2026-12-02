"""账号密码与 JWT：哈希、签发、校验和接口保护。"""

import pytest
from fastapi.testclient import TestClient

from helix import auth
from helix.server import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "DB_PATH", tmp_path / "helix.db")
    monkeypatch.delenv("HELIX_AUTH_DB", raising=False)
    monkeypatch.setenv("HELIX_JWT_SECRET", "test-secret")
    return TestClient(app)


def test_password_hash_roundtrip():
    stored = auth.hash_password("secret123")
    assert stored.startswith("pbkdf2_sha256$")
    assert stored != auth.hash_password("secret123")
    assert auth.verify_password("secret123", stored)
    assert not auth.verify_password("wrong", stored)


def test_token_roundtrip_tamper_and_expiry(client):
    user = auth.register("alice", "secret123")
    token = auth.issue_token(user)
    payload = auth.decode_token(token)
    assert payload["uid"] == user["id"]
    assert payload["sub"] == "alice"
    assert auth.decode_token(token + "x") is None
    assert auth.decode_token(auth.issue_token(user, ttl=-1)) is None


def test_register_login_and_protect_api(client):
    assert client.get("/api/meta").status_code == 401
    registered = client.post("/api/auth/register", json={"username": "alice", "password": "secret123"})
    assert registered.status_code == 200
    token = registered.json()["token"]
    assert registered.json()["user"]["username"] == "alice"

    duplicate = client.post("/api/auth/register", json={"username": "alice", "password": "secret123"})
    assert duplicate.status_code == 409

    wrong = client.post("/api/auth/login", json={"username": "alice", "password": "wrong"})
    assert wrong.status_code == 401

    login = client.post("/api/auth/login", json={"username": "alice", "password": "secret123"})
    assert login.status_code == 200
    token = login.json()["token"]

    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/meta", headers=headers).status_code == 200
    assert client.get("/api/runs", headers=headers).status_code == 200
    assert client.get("/api/meta", headers={"Authorization": "Bearer broken"}).status_code == 401


def test_register_rejects_short_password(client):
    response = client.post("/api/auth/register", json={"username": "bob", "password": "123"})
    assert response.status_code == 400
