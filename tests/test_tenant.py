"""账号隔离、运行配额和限流。"""

import os
import tempfile
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from helix import auth, persistence
from helix.engine import Engine
from helix.ratelimit import Limiter
from helix.server import app


def test_owner_round_trips_through_run_db(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path, owner="alice")
    assert persistence.summary(tmp_path / "run.db")["owner"] == "alice"
    resumed = Engine.resume(engine.id, workdir=tmp_path)
    assert resumed.owner == "alice"


def test_api_hides_other_users_runs(monkeypatch):
    auth.DB_PATH = Path(tempfile.mkdtemp()) / "users.db"
    os.environ["HELIX_JWT_SECRET"] = "tenant-test"
    client = TestClient(app)
    suffix = uuid.uuid4().hex[:8]
    alice = client.post("/api/auth/register", json={"username": f"alice-{suffix}", "password": "secret123"}).json()
    bob = client.post("/api/auth/register", json={"username": f"bob-{suffix}", "password": "secret123"}).json()
    run = client.post(
        "/api/runs",
        json={"scenario": "harbor"},
        headers={"Authorization": f"Bearer {alice['token']}"},
    ).json()
    assert client.get(
        f"/api/runs/{run['id']}",
        headers={"Authorization": f"Bearer {bob['token']}"},
    ).status_code == 404
    assert client.get(
        f"/api/runs/{run['id']}",
        headers={"Authorization": f"Bearer {alice['token']}"},
    ).status_code == 200


def test_run_quota_is_per_user(monkeypatch):
    auth.DB_PATH = Path(tempfile.mkdtemp()) / "users.db"
    os.environ["HELIX_JWT_SECRET"] = "quota-test"
    monkeypatch.setenv("HELIX_MAX_RUNS_PER_USER", "1")
    client = TestClient(app)
    token = client.post(
        "/api/auth/register",
        json={"username": f"quota-{uuid.uuid4().hex[:8]}", "password": "secret123"},
    ).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert client.post("/api/runs", json={"scenario": "harbor"}, headers=headers).status_code == 200
    assert client.post("/api/runs", json={"scenario": "harbor"}, headers=headers).status_code == 429


def test_limiter_blocks_after_limit():
    limiter = Limiter(2, 60)
    assert limiter.check("a")[0] is True
    assert limiter.check("a")[0] is True
    allowed, retry = limiter.check("a")
    assert allowed is False
    assert retry >= 1
    assert limiter.check("b")[0] is True
