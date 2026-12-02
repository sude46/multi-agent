"""模型重试、指标和健康检查。"""

import io
import json
import urllib.error
import urllib.request

import pytest
from fastapi.testclient import TestClient

from helix import metrics
from helix.model_client import ModelConfig, ModelError, OpenAIClient
from helix.server import app


class FakeResponse:
    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        return None

    def read(self) -> bytes:
        return json.dumps(self.payload).encode("utf-8")


def _client() -> OpenAIClient:
    return OpenAIClient(ModelConfig("https://example.test/v1", "key", "stub"))


def test_retry_then_success_records_tokens(monkeypatch):
    metrics.reset()
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(timeout)
        if len(calls) == 1:
            raise urllib.error.HTTPError(request.full_url, 500, "boom", {}, io.BytesIO(b""))
        return FakeResponse(
            {
                "choices": [{"message": {"content": "ok"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
            }
        )

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr("helix.model_client.time.sleep", lambda *_: None)
    assert _client().complete("system", "user") == "ok"
    assert len(calls) == 2
    data = metrics.snapshot()
    assert data["model_calls"] == 1
    assert data["model_retries"] == 1
    assert data["prompt_tokens"] == 10
    assert data["completion_tokens"] == 2
    assert data["total_tokens"] == 12
    assert data["latency_sum"] >= 0


def test_400_is_not_retried(monkeypatch):
    metrics.reset()
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(1)
        raise urllib.error.HTTPError(request.full_url, 400, "bad", {}, io.BytesIO(b""))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(ModelError):
        _client().complete("system", "user")
    assert len(calls) == 1
    assert metrics.snapshot()["model_errors"] == 1


def test_health_and_metrics_are_public():
    client = TestClient(app)
    health = client.get("/healthz")
    assert health.status_code == 200
    assert health.json()["ok"] is True
    assert "queue" in health.json()
    text = client.get("/metrics").text
    assert "helix_model_calls_total" in text
    assert "helix_model_cost_usd_total" in text
