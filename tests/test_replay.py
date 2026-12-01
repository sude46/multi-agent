"""回放不变量：存盘后结构完整，同一场景两次运行走同一条路。"""

from __future__ import annotations

import json

from helix.engine import Engine
from helix.replay import fingerprint, save, snapshot, verify


def _run(path):
    engine = Engine.start("streak", workdir=path)
    state = engine.play()
    assert state["status"] == "accepted", state["reason"]
    return engine


def test_replay_saves_and_verifies(tmp_path):
    engine = _run(tmp_path / "one")
    target = tmp_path / "replay.json"
    save(engine, target)
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["scenario"] == "streak"
    assert data["status"] == "accepted"
    assert data["messages"]
    assert all(message["kind"] for message in data["messages"])
    assert verify(data) == {"ok": True, "errors": []}


def test_replay_is_deterministic(tmp_path):
    first = snapshot(_run(tmp_path / "a"))
    second = snapshot(_run(tmp_path / "b"))
    assert first["beats"] and second["beats"]
    assert fingerprint(first) == fingerprint(second)


def test_replay_verify_catches_broken_causality(tmp_path):
    data = snapshot(_run(tmp_path / "c"))
    assert data["messages"]
    data["messages"][-1]["caused_by"] = "m-missing"
    result = verify(data)
    assert result["ok"] is False
    assert any("m-missing" in error for error in result["errors"])
