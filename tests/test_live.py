"""新委托：模型只选一拍。没配密钥就拒绝开场，坏回复不把运行打崩。"""

from __future__ import annotations

import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi import HTTPException

from helix.engine import Engine
from helix.model_client import ENV_BASE, ENV_KEY, ENV_NAME, ModelConfig, OpenAIClient
from helix.scenario import load_scenario
from helix.server import RUNS, create_run


BRIEF = "三个人一起吃饭，按份数把账单拆开。少喝的人算不算半份，余数归谁，先不要假设。"


def _clear_model_env(monkeypatch) -> None:
    for name in (ENV_BASE, ENV_KEY, ENV_NAME, "HELIX_CODER_COMMAND"):
        monkeypatch.delenv(name, raising=False)
    # 仓库根的 .env 是开发者的本机配置，这条用例要的是「没配模型」，不要把 .env 读进来。
    monkeypatch.setattr("helix.model_client._read_dotenv", lambda *args, **kwargs: {})


def _lane(engine, agent: str) -> dict:
    return next(item for item in engine.beats[-1]["lanes"] if item["agent"] == agent)


def test_config_hides_the_key_and_missing_env_is_empty():
    assert ModelConfig.from_env({}) is None
    config = ModelConfig.from_env({ENV_BASE: "http://127.0.0.1:9/v1", ENV_KEY: "secret-key", ENV_NAME: "stub"})
    public = json.dumps(config.public(), ensure_ascii=False)
    assert config.public()["configured"] is True
    assert config.public()["model"] == "stub"
    assert "secret-key" not in public


def test_new_brief_without_model_fails_and_harbor_post_still_starts(monkeypatch, tmp_path: Path):
    _clear_model_env(monkeypatch)
    engine = Engine.start_live(BRIEF, workdir=tmp_path / "live", coder=None)
    engine.beat()
    assert engine.status == "failed"
    assert ENV_BASE in engine.reason and ENV_KEY in engine.reason and ENV_NAME in engine.reason

    RUNS.clear()
    owner = {"username": f"test-live-{uuid.uuid4().hex[:8]}"}
    try:
        with pytest.raises(HTTPException) as refused:
            create_run({"brief": BRIEF}, owner)
        assert refused.value.status_code == 400
        assert ENV_KEY in refused.value.detail
        started = create_run({}, owner)
    finally:
        RUNS.clear()
    assert started["scenario"]["id"] == "harbor"
    assert started["status"] == "ready"


def test_artifact_shape_is_checked_before_it_lands(tmp_path: Path):
    from helix.protocol import ProtocolError

    engine = Engine.start_live(BRIEF, workdir=tmp_path / "live", model=object(), coder=None)
    with pytest.raises(ProtocolError):
        engine.check_artifact("prd", {"requirements": ["R1"], "open_questions": []})
    engine.check_artifact("prd", {"requirements": [], "open_questions": []})


def test_bad_action_is_refused_and_the_next_prompt_sees_it(tmp_path: Path):
    from helix.model_client import ScriptedModel

    model = ScriptedModel(
        [
            {"action": "tool", "tool": "stakeholder.ask", "args": {"question_ids": ["Q1"]}, "because": "想直接问"},
            {"action": "tool", "tool": "stakeholder.ask", "args": {"question_ids": ["Q1"]}, "because": "越权"},
            "这不是 JSON",
            {"action": "idle", "because": "等"},
            {"action": "idle", "because": "看过拒绝"},
            {"action": "idle", "because": "等"},
            {"action": "idle", "because": "等"},
            {"action": "idle", "because": "等"},
        ]
    )
    engine = Engine.start_live(BRIEF, workdir=tmp_path / "live", model=model, coder=None)
    engine.beat()
    assert engine.status == "running"
    assert _lane(engine, "analyst")["action"] == "refused"
    assert "预录口径" in _lane(engine, "analyst")["because"]
    assert _lane(engine, "architect")["action"] == "refused"
    assert "stakeholder.ask" in _lane(engine, "architect")["because"]
    assert _lane(engine, "verifier")["action"] == "refused"
    assert "JSON" in _lane(engine, "verifier")["because"]
    engine.beat()
    assert engine.status == "running"
    seen = json.loads(model.calls[4]["user"])
    assert seen["role"] == "analyst"
    assert "预录口径" in seen["last_refusal"]
    architect = json.loads(model.calls[1]["user"])
    assert "stakeholder.ask" not in architect["tools"]


def test_one_emit_lands_and_harbor_templates_stay_unused(monkeypatch, tmp_path: Path):
    from helix.model_client import ScriptedModel

    def boom(*args, **kwargs):
        raise AssertionError("港记模板不能出现在新委托里")

    harbor = load_scenario("harbor").domain
    monkeypatch.setattr(harbor, "render_ledger", boom)
    monkeypatch.setattr(harbor, "render_tests", boom)
    model = ScriptedModel(
        [
            {
                "action": "emit",
                "to": "architect",
                "kind": "handoff",
                "intent": "委托已入卷",
                "payload": {"artifact": "brief"},
                "because": "先交给方案",
            },
            {"action": "idle", "because": "等"},
            {"action": "idle", "because": "等"},
            {"action": "idle", "because": "等"},
        ]
    )
    engine = Engine.start_live(BRIEF, workdir=tmp_path / "live", model=model, coder=None)
    engine.beat()
    assert engine.status == "running"
    letters = engine.mailbox.boxes["architect"]
    assert len(letters) == 1
    assert letters[0]["from"] == "analyst"
    assert letters[0]["kind"] == "handoff"
    assert letters[0]["payload"]["artifact"] == "brief"
    assert engine.scenario.domain is None


def test_openai_compatible_call_sends_the_model_and_not_the_key_in_the_body(tmp_path: Path):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            self.server.seen = json.loads(self.rfile.read(length).decode("utf-8"))
            self.server.auth = self.headers.get("Authorization")
            body = json.dumps(
                {"choices": [{"message": {"content": json.dumps({"action": "idle", "because": "接口通了"})}}]}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    key = "secret-key"
    try:
        port = server.server_address[1]
        client = OpenAIClient(ModelConfig(f"http://127.0.0.1:{port}/v1", key, "stub-model"))
        engine = Engine.start_live(BRIEF, workdir=tmp_path / "live", model=client, coder=None)
        engine.beat()
        assert engine.status == "running"
        assert _lane(engine, "analyst")["action"] == "idle"
        assert server.seen["model"] == "stub-model"
        assert server.auth == f"Bearer {key}"
        assert key not in json.dumps(server.seen, ensure_ascii=False)
        assert key not in json.dumps(client.config.public(), ensure_ascii=False)
    finally:
        server.shutdown()
